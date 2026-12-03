;;; soma-org.el --- Literate Python experiments -*- lexical-binding: t; -*-
(require 'cl-lib)
(require 'subr-x)

(defvar soma-org--sequence 0)
(defvar soma-org--pending (make-hash-table :test #'eql))

(defun soma-org--block ()
  (let ((node (org-element-context)))
    (when (and (eq (org-element-type node) 'src-block)
               (equal (org-element-property :language node) "python"))
      node)))

(defun soma-org--signature (info)
  ;; A marker follows unrelated edits above the block. Its contents and headers
  ;; must still describe the original experiment when the result arrives.
  (list (nth 1 info) (nth 2 info) (nth 4 info)))

(defun soma-org--execute (&optional debug)
  "Run a Python block at point. Leave other contexts to regular Org dispatch."
  (when-let ((block (and (not org-babel-no-eval-on-ctrl-c-ctrl-c) (soma-org--block))))
    (let* ((info (org-babel-get-src-block-info 'no-eval block))
           (params (nth 2 info))
           (start (nth 5 info))
           (results (split-string (or (cdr (assq :results params)) "")))
           (session (cdr (assq :session params))))
      (unless (member session '(nil "" "none" "soma"))
        (user-error "Use :session soma for the shared browser REPL"))
      (when (or (cl-intersection (mapcar #'car params) '(:var :file :wrap :post :dir))
                (equal (cdr (assq :cache params)) "yes")
                (org-babel-noweb-p params :eval))
        (user-error "Soma supports direct Python blocks with output or value results"))
      (dolist (option results)
        (unless (member option '("output" "value" "verbatim" "scalar" "replace" "append" "prepend" "none" "silent"))
          (user-error "Unsupported Soma result format: %s" option)))
      (when (and (org-babel-check-evaluate info) (org-babel-confirm-evaluate info))
        (maphash (lambda (_ record)
                   (let ((overlay (car record)))
                     (when (and (eq (current-buffer) (overlay-buffer overlay))
                                (= start (overlay-start overlay)))
                       (user-error "This Python block is already queued or running"))))
                 soma-org--pending)
        (let* ((overlay (make-overlay start (org-element-property :end block) nil t nil))
               (id (cl-incf soma-org--sequence)))
          (overlay-put overlay 'evaporate t)
          (puthash id (list overlay (soma-org--signature info) results) soma-org--pending)
          (condition-case err
              (funcall (if debug #'soma-debug--launch #'soma--send)
                       (append (unless debug (list :type "eval"))
                               (list :kind "Org block" :orgId id :revision (soma-debug--remember)
                                :orgMode (if (member "output" results) "output" "value")
                                :file (or buffer-file-name (buffer-name))
                                :line (1+ (line-number-at-pos start t)) :code (nth 1 info))))
            (error (remhash id soma-org--pending) (delete-overlay overlay)
                   (signal (car err) (cdr err))))
          (message "Sent Python block to Soma"))))
    t))

(defun soma-org--insert (signature results text)
  "Insert TEXT only when the block at point still matches SIGNATURE."
  (let* ((block (and (derived-mode-p 'org-mode) (soma-org--block)))
         (info (and block (org-babel-get-src-block-info 'no-eval block))))
    (cond
     ((not (and info (= (point) (nth 5 info))
                (equal signature (soma-org--signature info))))
      (message "Python block changed; its result is in the REPL"))
     ((or buffer-read-only (member "none" results) (member "silent" results))
      (message "Python block finished; see the REPL"))
     (t
      (let ((insertion (or (car (cl-intersection '("append" "prepend") results :test #'equal))
                           "replace")))
        (atomic-change-group
          (org-babel-insert-result text (list insertion "verbatim") info)))))))

(defun soma-org--result (event)
  (interactive "e")
  (let* ((msg (cadr event)) (id (plist-get msg :id)) (record (gethash id soma-org--pending)))
    (when record
      (remhash id soma-org--pending)
      (pcase-let ((`(,overlay ,signature ,results) record))
        (unwind-protect
            (if (plist-get msg :cancelled)
                (message "Org block: %s" (plist-get msg :cancelled))
              (when (overlay-buffer overlay)
                (with-current-buffer (overlay-buffer overlay)
                  (save-excursion
                    (save-restriction
                      (widen)
                      (goto-char (overlay-start overlay))
                      (soma-org--insert signature results (plist-get msg :text)))))))
          (delete-overlay overlay))))))

(soma-editor-bind "org-result" 'soma-org-result #'soma-org--result soma-org--pending)
;; Follow Wasmacs's cold-load GC precaution for Org's bytecode dependencies.
;; Reclaim temporary objects first, then restore Doom's normal GC policy
;; before entering the user's major-mode hooks.
(defun soma-org--first-file-mode ()
  (garbage-collect)
  (with-delayed-gc! (require 'org))
  (org-mode))

(defconst soma-org--initial-mode-entry '("\\.org\\'" . soma-org--first-file-mode))
(unless (featurep 'org)
  (add-to-list 'auto-mode-alist soma-org--initial-mode-entry))

(with-eval-after-load 'org
  (setq auto-mode-alist (delq soma-org--initial-mode-entry auto-mode-alist))
  (add-hook 'org-ctrl-c-ctrl-c-hook #'soma-org--execute))

(defun soma-org-open-example ()
  "Open a local Org notebook with two runnable NumPy experiments."
  (interactive)
  (find-file "/home/user/lab-notes.org")
  (when (and (not (file-exists-p buffer-file-name)) (zerop (buffer-size)))
    (insert "#+title: Signal notebook\n\n"
            "Run each block with C-c C-c. Save your notes and results with C-x C-s.\n\n"
            "* Sample a signal\n"
            "#+begin_src python :session soma :results output\n"
            "import numpy as np\n"
            "phase = np.linspace(0, 2*np.pi, 64)\n"
            "wave = np.sin(phase)\n"
            "plot(phase, wave, title=\"Sampled signal\")\n"
            "print(f\"{wave.size} samples, peak {wave.max():.3f}\")\n"
            "#+end_src\n\n"
            "* Compare pairs of samples\n"
            "#+begin_src python :session soma :results value\n"
            "field = np.outer(wave, wave)\n"
            "surface(field, title=\"Signal products\")\n"
            "field.shape\n"
            "#+end_src\n")
    (goto-char (point-min))
    (search-forward "#+begin_src")
    (beginning-of-line)))
