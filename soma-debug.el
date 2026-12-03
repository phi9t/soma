;;; soma-debug.el --- Python debugger in the live browser kernel -*- lexical-binding: t; -*-
(require 'cl-lib)
(require 'subr-x)

(defface soma-debug-breakpoint '((t :inherit error :weight bold))
  "Face for a breakpoint in a Python or Org buffer.")
(defface soma-debug-current-line '((t :inherit highlight :extend t))
  "Face for the source line selected in the Debug panel.")

(defvar-local soma-debug--breakpoints nil)
(defvar-local soma-debug--cached-hash nil)
(defvar soma-debug--snapshots nil)
(defvar soma-debug--marker nil)
(defvar soma-debug--deferred-location nil)
(defvar soma-debug--sequence 0)
(defvar soma-debug--editor-id nil)
(defvar soma-debug--run-id nil)
(defvar soma-debug--stop-id nil)
(defvar soma-debug--state "idle")
(defvar soma-debug--snap-view nil)

(defun soma-debug--file ()
  (or buffer-file-name (buffer-name)))

(defun soma-debug--revision ()
  "Hash the entire current buffer, including unsaved text outside narrowing."
  (let ((tick (buffer-chars-modified-tick)))
    (unless (equal tick (car soma-debug--cached-hash))
      (save-restriction
        (widen)
        (let ((coding-system-for-write 'utf-8-unix))
          (setq soma-debug--cached-hash
                (cons tick (secure-hash 'sha256 (current-buffer)))))))
    (cdr soma-debug--cached-hash)))

(defun soma-debug--remember ()
  "Remember an executed revision for later source navigation and post-mortem."
  (let* ((revision (soma-debug--revision))
         (key (cons (soma-debug--file) revision)))
    (save-restriction
      (widen)
      (when (and (<= (buffer-size) 500000) (not (assoc key soma-debug--snapshots)))
        (push (cons key (buffer-substring-no-properties (point-min) (point-max)))
              soma-debug--snapshots)
        (when (nthcdr 8 soma-debug--snapshots)
          (setcdr (nthcdr 7 soma-debug--snapshots) nil))))
    revision))

(defun soma-debug--clear-line ()
  (setq soma-debug--deferred-location nil)
  (when (overlayp soma-debug--marker) (delete-overlay soma-debug--marker))
  (setq soma-debug--marker nil))

(defun soma-debug--edited (&rest _)
  ;; Continuing to highlight an old line in freshly edited source is misleading.
  (when (and (overlayp soma-debug--marker)
             (eq (current-buffer) (overlay-buffer soma-debug--marker)))
    (soma-debug--clear-line)))

(defun soma-debug--paint-breakpoint (bp)
  (let* ((condition (overlay-get bp 'soma-condition))
         (problem (overlay-get bp 'soma-problem))
         (hint (concat (or problem "Python breakpoint")
                       (if condition (concat " if " condition) ""))))
    (overlay-put bp 'help-echo hint)
    (overlay-put bp 'before-string
                 (propertize (cond (problem "? ") (condition "◆ ") (t "● "))
                             'face 'soma-debug-breakpoint 'help-echo hint))))

(defun soma-debug--buffer-points ()
  (save-restriction
    (widen)
    (let ((file (soma-debug--file)) (revision (soma-debug--revision)))
      (delq nil
            (mapcar (lambda (bp)
                      (when (overlay-buffer bp)
                        (append (list :file file :revision revision
                                      :line (line-number-at-pos (overlay-start bp) t))
                                (when-let ((condition (overlay-get bp 'soma-condition)))
                                  (list :condition condition)))))
                    soma-debug--breakpoints)))))

(defun soma-debug--all-points ()
  (vconcat
   (cl-loop for buffer in (buffer-list)
            when (buffer-local-value 'soma-debug--breakpoints buffer)
            append (with-current-buffer buffer (soma-debug--buffer-points)))))

(defun soma-debug--command (name &rest args)
  (unless (or (equal soma-debug--state "paused")
              (and (equal name "terminate") (equal soma-debug--state "running")))
    (user-error "The Python debugger is %s" soma-debug--state))
  (soma--send (append (list :type "debug-command" :command name
                            :editorId soma-debug--editor-id :runId soma-debug--run-id)
                      (when soma-debug--stop-id (list :stopId soma-debug--stop-id))
                      args)))

(defun soma-debug-toggle-breakpoint (edit-condition)
  "Toggle a breakpoint on this line. With a prefix, set its Python condition."
  (interactive "P")
  (when buffer-read-only (user-error "Set breakpoints in the editable source buffer"))
  (unless (or (derived-mode-p 'python-mode 'python-ts-mode)
              (and (derived-mode-p 'org-mode) (soma-org--block)))
    (user-error "Place point in Python source"))
  (let* ((line (line-number-at-pos nil t))
         (existing (cl-find-if (lambda (bp) (and (overlay-buffer bp)
                                            (= line (line-number-at-pos (overlay-start bp) t))))
                               soma-debug--breakpoints))
         (condition (when edit-condition
                      (string-trim (read-string "Break when (blank for always): "
                                                (and existing (overlay-get existing 'soma-condition)))))))
    (cond ((and existing (not edit-condition))
           (setq soma-debug--breakpoints (delq existing soma-debug--breakpoints))
           (delete-overlay existing))
          (t
           (unless existing
             (setq existing (make-overlay (line-beginning-position) (line-beginning-position) nil t t))
             (push existing soma-debug--breakpoints))
           (overlay-put existing 'soma-condition (unless (string-empty-p (or condition "")) condition))
           (overlay-put existing 'soma-problem nil)
           (soma-debug--paint-breakpoint existing)))
    (when (equal soma-debug--state "paused")
      (soma-debug--command "setBreakpoints" :file (soma-debug--file) :revision (soma-debug--revision)
                           :breakpoints (vconcat (soma-debug--buffer-points))))
    (message "%s breakpoint on line %d%s"
             (if (and existing (overlay-buffer existing)) "Set" "Cleared") line
             (if (equal soma-debug--state "running") " for the next run" ""))))

(defun soma-debug--start-request (message)
  (unless (equal soma-debug--state "idle")
    (user-error "The Python debugger is already %s" soma-debug--state))
  (setq soma-debug--editor-id (cl-incf soma-debug--sequence)
        soma-debug--state "starting")
  (condition-case err
      (soma--send (append message (list :editorId soma-debug--editor-id)))
    (error (setq soma-debug--editor-id nil soma-debug--state "idle")
           (signal (car err) (cdr err)))))

(defun soma-debug--launch (msg)
  (let* ((points (soma-debug--all-points))
         (call (equal (plist-get msg :kind) "call"))
         (file (plist-get msg :file))
         (first (plist-get msg :line))
         (last (+ first (cl-count ?\n (plist-get msg :code))))
         (in-range (seq-some (lambda (bp)
                               (or call (and (equal file (plist-get bp :file))
                                             (<= first (plist-get bp :line) last)))) points)))
    (soma-debug--start-request
     (append (list :type "debug-launch" :breakpoints points
                   :stopOnEntry (if in-range :false t))
             msg))))

(defun soma-debug-call (expression)
  "Debug a call to a function already loaded in the current Python kernel."
  (interactive
   (list (read-string "Python call: "
                      (when-let ((name (and (derived-mode-p 'python-mode 'python-ts-mode)
                                            (python-info-current-defun))))
                        (concat name "(")))))
  (when (string-empty-p (string-trim expression)) (user-error "Enter a Python call"))
  (soma-debug--launch (list :file "<debug-call>" :revision (secure-hash 'sha256 expression)
                            :code expression :line 1 :kind "call")))

(defun soma-debug (call)
  "Debug the region, buffer, or Org Python block. With a prefix, debug a call."
  (interactive "P")
  (cond (call (call-interactively #'soma-debug-call))
        ((derived-mode-p 'org-mode)
         (unless (soma-org--execute t) (user-error "Place point in an Org Python block")))
        ((derived-mode-p 'python-mode 'python-ts-mode)
         (let ((region (use-region-p)))
           (save-restriction
             (widen)
             (let* ((beg (if region (region-beginning) (point-min)))
                    (end (if region (region-end) (point-max)))
                    (code (buffer-substring-no-properties beg end)))
               (when (string-empty-p (string-trim code)) (user-error "Select some Python to debug"))
               (soma-debug--launch (list :file (soma-debug--file) :revision (soma-debug--remember)
                                         :code code :line (line-number-at-pos beg t)
                                         :kind (if region "region" "buffer")))))))
        (t (user-error "Open a Python file or an Org Python block"))))

(defun soma-debug-post-mortem ()
  "Inspect the last uncaught Python exception in the current kernel."
  (interactive)
  (soma-debug--start-request '(:type "debug-post-mortem")))

(defun soma-debug-continue () (interactive) (soma-debug--command "continue"))
(defun soma-debug-step-over () (interactive) (soma-debug--command "next"))
(defun soma-debug-step-into () (interactive) (soma-debug--command "stepIn"))
(defun soma-debug-step-out () (interactive) (soma-debug--command "stepOut"))
(defun soma-debug-stop () (interactive) (soma-debug--command "terminate"))
(defun soma-debug-inspect (expression)
  "Evaluate EXPRESSION in the selected stack frame and show it in Debug."
  (interactive (list (read-string "Inspect Python expression: " (thing-at-point 'symbol t))))
  (soma-debug--command "inspect" :expression expression))

;; Wasmacs supplies a minimal termcap. Decode xterm's actual sequences to
;; ordinary Emacs function-key events, preserving their normal bindings outside
;; a debug session and avoiding insertion of a trailing tilde into user code.
(dolist (entry '(("\e[15~" . [f5]) ("\e[21~" . [f10])
                 ("\e[23~" . [f11]) ("\e[23;2~" . [S-f11])))
  (define-key input-decode-map (car entry) (cdr entry)))

(define-minor-mode soma-debug-session-mode
  "Enable debugger function keys while a session is active."
  :global t :keymap (let ((map (make-sparse-keymap)))
                      (define-key map (kbd "<f5>") #'soma-debug-continue)
                      (define-key map (kbd "<f10>") #'soma-debug-step-over)
                      (define-key map (kbd "<f11>") #'soma-debug-step-into)
                      (define-key map (kbd "<S-f11>") #'soma-debug-step-out)
                      map))

(defun soma-debug--source-buffer (file revision)
  (when (and (stringp file) (stringp revision))
    (let* ((live (or (get-file-buffer file) (get-buffer file)))
           (text (cdr (assoc (cons file revision) soma-debug--snapshots))))
      (cond ((and live (with-current-buffer live (equal (soma-debug--revision) revision))) live)
            (text
             (unless (buffer-live-p soma-debug--snap-view)
               (setq soma-debug--snap-view (generate-new-buffer "*Soma executed source*")))
             (with-current-buffer soma-debug--snap-view
               (let ((inhibit-read-only t))
                 (erase-buffer) (insert text) (special-mode)
                 (setq-local header-line-format (format "Executed source  %s  %.12s" file revision))
                 (setq buffer-read-only t)))
             soma-debug--snap-view)))))

(defun soma-debug--line-preview (file line text)
  ;; A caller may outlive Emacs's bounded source history, including a REPL
  ;; function or a long-lived imported definition. Python retained this line.
  (unless (buffer-live-p soma-debug--snap-view)
    (setq soma-debug--snap-view (generate-new-buffer "*Soma executed source*")))
  (with-current-buffer soma-debug--snap-view
    (let ((inhibit-read-only t))
      (erase-buffer) (insert text) (special-mode)
      (setq-local header-line-format (format "Executed line  %s:%d" file line))
      (setq buffer-read-only t)))
  soma-debug--snap-view)

(defun soma-debug--resume-navigation ()
  ;; The command which opened the minibuffer must finish before selecting the
  ;; stopped source. Later debugger events supersede this location.
  (when soma-debug--deferred-location
    (run-at-time 0 nil (lambda ()
                         (when (and soma-debug--deferred-location (not (active-minibuffer-window)))
                           (soma-debug--location soma-debug--deferred-location))))))

(add-hook 'minibuffer-exit-hook #'soma-debug--resume-navigation)

(defun soma-debug--location (msg)
  (soma-debug--clear-line)
  (if (active-minibuffer-window)
      (setq soma-debug--deferred-location msg)
    (soma-debug--show-location msg)))

(defun soma-debug--show-location (msg)
  (let* ((file (plist-get msg :file)) (line (plist-get msg :line))
         (buf (soma-debug--source-buffer file (plist-get msg :revision))))
    (when (and (not buf) (stringp file) (integerp line) (stringp (plist-get msg :sourceLine)))
      (setq buf (soma-debug--line-preview file line (plist-get msg :sourceLine))
            line 1))
    (when (and buf (integerp line) (> line 0))
      (pop-to-buffer-same-window buf)
      (let ((window (selected-window)))
        (with-current-buffer buf
          (widen)
          (goto-char (point-min))
          (when (zerop (forward-line (1- line)))
            (setq soma-debug--marker (make-overlay (point) (min (point-max) (1+ (line-end-position)))))
            (overlay-put soma-debug--marker 'face 'soma-debug-current-line)
            (overlay-put soma-debug--marker 'before-string (propertize "▶ " 'face 'soma-debug-current-line))
            (overlay-put soma-debug--marker 'priority 1000)
            (add-hook 'before-change-functions #'soma-debug--edited nil t)
            (when (window-live-p window) (set-window-point window (point)))))))))

(defun soma-debug--event (event)
  (let* ((msg (cadr event)) (state (plist-get msg :state)) (id (plist-get msg :editorId))
         (run (plist-get msg :runId)))
    (when (and (equal id soma-debug--editor-id)
               (or (not run) (not soma-debug--run-id) (equal run soma-debug--run-id)))
      (pcase state
        ((or "paused" "running")
         (setq soma-debug--state state soma-debug--run-id run
               soma-debug--stop-id (plist-get msg :stopId))
         (soma-debug-session-mode 1)
         (if (equal state "paused") (soma-debug--location msg) (soma-debug--clear-line)))
        ((or "ended" "rejected")
         (soma-debug--clear-line)
         (soma-debug-session-mode -1)
         (setq soma-debug--state "idle" soma-debug--editor-id nil
               soma-debug--run-id nil soma-debug--stop-id nil)
         (when-let ((reason (plist-get msg :reason)))
           (unless (string-empty-p reason) (message "Debugger: %s" reason))))))))

(defun soma-debug--verified (event)
  (let* ((msg (cadr event)) (file (plist-get msg :file))
         (buffer (and (stringp file) (or (get-file-buffer file) (get-buffer file)))))
    (when (and (equal (plist-get msg :editorId) soma-debug--editor-id) buffer)
      (with-current-buffer buffer
        (when (equal (plist-get msg :revision) (soma-debug--revision))
          (dolist (item (plist-get msg :breakpoints))
            (when-let ((bp (cl-find (plist-get item :line) soma-debug--breakpoints
                                    :key (lambda (o) (line-number-at-pos (overlay-start o) t)))))
              (overlay-put bp 'soma-problem
                           (unless (plist-get item :verified)
                             (or (plist-get item :message) "No executable line here")))
              (soma-debug--paint-breakpoint bp))))))))

(defconst soma-debug--example-text
  (concat "# C-c d starts debugging. Inspect scores at the breakpoint.\n"
            "import numpy as np\n\n"
            "def attention(q, k, v):\n"
            "    scores = (q @ k.T) / np.sqrt(q.shape[-1])\n"
            "    shifted = scores - scores.max(axis=-1, keepdims=True)\n"
            "    weights = np.exp(shifted)\n"
            "    weights /= weights.sum(axis=-1, keepdims=True)\n"
            "    return weights @ v\n\n"
            "rng = np.random.default_rng(7)\n"
            "q, k, v = rng.normal(size=(3, 8, 4))\n"
            "result = attention(q, k, v)\nresult.shape\n"))

(defun soma-debug-open-example ()
  "Open a NumPy attention example with a breakpoint inside softmax."
  (interactive)
  (find-file "/home/user/debug-attention.py")
  (when (and (or (buffer-modified-p) (file-exists-p buffer-file-name) (> (buffer-size) 0))
             (not (equal (buffer-string) soma-debug--example-text)))
    ;; Preserve a user's edited example, including unsaved changes.
    (switch-to-buffer (generate-new-buffer "soma-attention-example.py"))
    (python-mode))
  (when (zerop (buffer-size)) (insert soma-debug--example-text))
  (goto-char (point-min)) (search-forward "    weights = ")
  (beginning-of-line)
  (unless (cl-find (point) soma-debug--breakpoints :key #'overlay-start)
    (soma-debug-toggle-breakpoint nil)))

(defun soma-debug--action (event)
  (let ((action (plist-get (cadr event) :action)))
    (condition-case err
        (progn
          (when (active-minibuffer-window) (user-error "Finish the Emacs minibuffer prompt first"))
          (with-current-buffer (window-buffer (selected-window))
            (pcase action
              ("launch" (soma-debug nil))
              ("example" (soma-debug-open-example) (soma-debug nil))
              ("toggleBreakpoint" (soma-debug-toggle-breakpoint nil))
              ("postmortem" (soma-debug-post-mortem)))))
      (user-error
       (message "%s" (error-message-string err))
       (soma--send (list :type "debug-editor-error" :reason (error-message-string err)))))))

(soma-editor-bind "debug-state" 'soma-debug-event #'soma-debug--event
                  (lambda () (not (equal soma-debug--state "idle"))))
(soma-editor-bind "debug-action" 'soma-debug-event #'soma-debug--action)
(soma-editor-bind "debug-breakpoints" 'soma-debug-event #'soma-debug--verified)
(define-key python-mode-map (kbd "C-c b") #'soma-debug-toggle-breakpoint)
(define-key python-mode-map (kbd "C-c d") #'soma-debug)
(with-eval-after-load 'org
  (define-key org-mode-map (kbd "C-c b") #'soma-debug-toggle-breakpoint)
  (define-key org-mode-map (kbd "C-c d") #'soma-debug))

(provide 'soma-debug)
