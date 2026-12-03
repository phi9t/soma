;;; ty.el --- Browser-local Python language services -*- lexical-binding: t; -*-
(require 'cl-lib)
(require 'json)
(require 'xref)
(require 'subr-x)
(defvar soma-ty--sequence 0)
(defvar soma-ty--pending (make-hash-table :test #'eql))
(defvar-local soma-ty--completion-cache nil)
(defconst soma-ty--root "/home/user/")

(defun soma-ty--path-p (path)
  (and (stringp path)
       (string-prefix-p soma-ty--root (expand-file-name path))
       (string-match-p "\\.pyi?\\'" path)
       (not (file-remote-p path))))

(defun soma-ty--snapshot (&optional require-complete)
  "Collect open buffers and saved project sources, within the analysis budget."
  (let ((seen (make-hash-table :test #'equal))
        (budget 300000) (count 0) files incomplete)
    (cl-labels
        ((add (path contents)
           (unless (gethash path seen)
             (if (or (>= count 64) (> (length contents) budget))
                 (setq incomplete t)
               (puthash path t seen)
               (cl-incf count)
               (cl-decf budget (length contents))
               (push (list :path path :text contents) files))))
         (from-buffer (buf)
           (with-current-buffer buf
             (when (soma-ty--path-p buffer-file-name)
               (save-restriction
                 (widen)
                 (add buffer-file-name (buffer-substring-no-properties (point-min) (point-max))))))))
      (from-buffer (current-buffer))
      (unless files (user-error "Open a Python file under /home/user (maximum 300k characters)"))
      (dolist (buf (buffer-list)) (from-buffer buf))
      (let ((dirs (list soma-ty--root)) (visited 0))
        (while (and dirs (< visited 128) (< count 64) (> budget 0))
          (let ((dir (pop dirs)))
            (cl-incf visited)
            (dolist (path (directory-files dir t directory-files-no-dot-files-regexp))
              (unless (or (string-prefix-p "." (file-name-nondirectory path)) (file-symlink-p path))
                (cond
                 ((file-directory-p path) (push path dirs))
                 ((and (soma-ty--path-p path) (not (gethash path seen)) (file-regular-p path))
                  (if (> (file-attribute-size (file-attributes path)) (min budget 64000))
                      (setq incomplete t)
                    (with-temp-buffer
                      (insert-file-contents path)
                      (add path (buffer-string))))))))))
        (when dirs (setq incomplete t))))
    (when (and require-complete incomplete)
      (user-error "Project exceeds the ty snapshot limit; rename needs the entire project"))
    (vconcat (nreverse files))))


(defun soma-ty--position (line column)
  "Return buffer position for ty's one-based Unicode code-point coordinates."
  (save-excursion
    (save-restriction
      (widen)
      (goto-char (point-min))
      (forward-line (max 0 (1- line)))
      (min (line-end-position) (+ (point) (max 0 (1- column)))))))

(defun soma-ty--request (operation callback &optional prefix ignore-point quiet params snapshot on-error)
  (unless (soma-ty--path-p buffer-file-name)
    (user-error "Save the Python file under /home/user first"))
  (let* ((id (cl-incf soma-ty--sequence))
         (buf (current-buffer)) (tick (buffer-chars-modified-tick)) (pos (point))
         (line (line-number-at-pos nil t))
         (column (1+ (- (point) (line-beginning-position))))
         (files (or snapshot (soma-ty--snapshot))))
    (maphash (lambda (key item)
               (when (and (eq buf (plist-get item :buffer))
                          (equal operation (plist-get item :operation))
                          (eq quiet (plist-get item :quiet)))
                 (remhash key soma-ty--pending)))
             soma-ty--pending)
    (puthash id (list :buffer buf :tick tick :point pos :ignore-point ignore-point
                      :operation operation :callback callback :on-error on-error :quiet quiet) soma-ty--pending)
    (run-at-time 30 nil
                 (lambda () (when (gethash id soma-ty--pending)
                              (remhash id soma-ty--pending)
                              (if on-error (funcall on-error "Request expired")
                                (unless quiet (message "ty: request expired"))))))
    (soma--send (append (list :type "ty-request" :id id :operation operation
                      :path buffer-file-name :files files :line line :column column
                      :prefix (or prefix "")) params))
    (unless (or ignore-point quiet) (message "ty: %s…" operation))))

(defun soma-ty--handle-message (event)
  (interactive "e")
  (let* ((msg (cadr event)) (id (plist-get msg :id))
         (req (gethash id soma-ty--pending)))
    (when (and req (equal (plist-get msg :type) "ty-response"))
      (remhash id soma-ty--pending)
      (let ((buf (plist-get req :buffer)))
        (when (and (buffer-live-p buf)
                   (or (plist-get req :ignore-point)
                       (and (eq buf (current-buffer))
                            (= (point) (plist-get req :point)))))
          (with-current-buffer buf
            (when (= (buffer-chars-modified-tick) (plist-get req :tick))
              (if-let ((err (plist-get msg :error)))
                  (if-let ((handler (plist-get req :on-error))) (funcall handler err)
                    (message "ty: %s" err))
                (funcall (plist-get req :callback) (plist-get msg :result))))))))))
(soma-editor-bind "ty-response" 'soma-ty-message #'soma-ty--handle-message soma-ty--pending)

(defun soma-ty--completion-data (beg end candidates)
  (let* ((names (delete-dups (mapcar (lambda (c) (plist-get c :name)) candidates)))
         (table (lambda (string pred action)
                  (if (eq action 'metadata)
                      '(metadata (category . soma-ty) (display-sort-function . identity)
                                 (cycle-sort-function . identity))
                    (complete-with-action action names string pred)))))
    (list beg end table
          :annotation-function
          (lambda (name)
            (let ((detail (plist-get (cl-find name candidates :key
                                             (lambda (c) (plist-get c :name))
                                             :test #'equal) :detail)))
              (if (string-empty-p (or detail "")) "" (concat "  " detail))))
          :exclusive 'no)))

(defun soma-ty--bounds ()
  (cons (save-excursion (skip-syntax-backward "w_") (point)) (point)))

(defun soma-ty--capf ()
  (when (and soma-ty--completion-cache
             (equal (car soma-ty--completion-cache)
                    (list (buffer-chars-modified-tick) (point))))
    (cdr soma-ty--completion-cache)))

(defun soma-ty-complete ()
  "Request type-aware candidates at point; use native Emacs completion."
  (interactive)
  (soma-ty--clear-preview)
  (if (soma-ty--capf)
      (completion-at-point)
    (pcase-let* ((bounds (soma-ty--bounds))
                 (beg (car bounds)) (end (cdr bounds))
                 (prefix (buffer-substring-no-properties beg end)))
      (soma-ty--request
       "completion"
       (lambda (items)
         (if (null items) (message "ty: no matching completions")
           (setq soma-ty--completion-cache
                 (cons (list (buffer-chars-modified-tick) (point))
                       (soma-ty--completion-data beg end items)))
           (completion-at-point)))
       prefix))))

(defun soma-ty-tab ()
  "Complete a dotted Python API, otherwise retain ordinary indentation."
  (interactive)
  (if (and (not (nth 8 (syntax-ppss)))
           (eq (char-before (car (soma-ty--bounds))) ?.))
      (soma-ty-complete)
    (indent-for-tab-command)))

(defun soma-ty--display (name text)
  (if (string-empty-p (or text ""))
      (message "ty: no information at point")
    (let ((buffer (get-buffer-create name)))
      (with-current-buffer buffer
        (let ((inhibit-read-only t))
          (erase-buffer) (insert text) (goto-char (point-min)) (special-mode)))
      (display-buffer buffer))))

(defun soma-ty-hover ()
  (interactive)
  (soma-ty--request "hover" (lambda (text) (soma-ty--display "*ty documentation*" text))))

(defun soma-ty-signature ()
  (interactive)
  (soma-ty--request "signature" (lambda (text) (soma-ty--display "*ty signature*" text))))

(defun soma-ty-definition ()
  (interactive)
  (soma-ty--request
   "definition"
   (lambda (targets)
     (if (null targets) (message "ty: no definition found")
       (let* ((target (car targets)) (path (plist-get target :path))
              (line (plist-get target :line)) (col (plist-get target :column))
              (source (plist-get target :source)))
         (xref-push-marker-stack)
         (cond ((soma-ty--path-p path)
                (find-file path)
                (goto-char (soma-ty--position line col)))
               (source
                (let ((buf (get-buffer-create (concat "*ty: " path "*"))))
                  (pop-to-buffer buf)
                  (let ((inhibit-read-only t))
                    (erase-buffer)
                    (insert (format "# %s (source excerpt beginning at line %s)\n"
                                    path (plist-get target :first)))
                    (insert source)
                    (python-mode)
                    (setq buffer-read-only t)
                    (goto-char (soma-ty--position
                                (+ 2 (- line (plist-get target :first))) col)))))
               (t (message "ty: %s:%d:%d" path line col))))))))

(defun soma-ty-check ()
  "Show static diagnostics in a separate read-only buffer."
  (interactive)
  (soma-ty--request
   "diagnostics"
   (lambda (items)
     (soma-ty--display
      "*ty diagnostics*"
      (if (null items) "No type diagnostics."
        (mapconcat
         (lambda (d)
           (let ((p (plist-get (plist-get d :range) :start)))
             (format "%d:%d [%s] %s" (plist-get p :line) (plist-get p :column)
                     (plist-get d :id) (plist-get d :message))))
         items "\n\n")))) nil t))

(defvar-local soma-ty--preview nil)
(defvar-local soma-ty--preview-timer nil)

(defun soma-ty--clear-preview ()
  (when (overlayp soma-ty--preview)
    (delete-overlay soma-ty--preview)
    (setq soma-ty--preview nil))
  (when (timerp soma-ty--preview-timer)
    (cancel-timer soma-ty--preview-timer)
    (setq soma-ty--preview-timer nil)))

(defun soma-ty--preview-request (buffer tick pos)
  (when (and (eq (current-buffer) buffer)
             (= tick (buffer-chars-modified-tick)) (= pos (point))
             (soma-ty--path-p buffer-file-name))
    (pcase-let* ((bounds (soma-ty--bounds))
                 (beg (car bounds)) (end (cdr bounds))
                 (prefix (buffer-substring-no-properties beg end)))
      (condition-case nil
          (soma-ty--request
           "completion"
           (lambda (items)
             (when items
               (setq soma-ty--completion-cache
                     (cons (list (buffer-chars-modified-tick) (point))
                           (soma-ty--completion-data beg end items)))
               (when (and (= (point) end)
                          (not (active-minibuffer-window)))
                 (let* ((name (plist-get (car items) :name))
                        (suffix (if (= (length items) 1)
                                    (substring name (length prefix))
                                  (format "  [%d matches; TAB]" (length items)))))
                   (unless (string-empty-p suffix)
                     (setq soma-ty--preview (make-overlay end end nil t t))
                     (overlay-put soma-ty--preview 'after-string
                                  (propertize suffix 'face 'shadow)))))))
           prefix nil t)
        (error nil)))))

(defun soma-ty--post-command ()
  ;; No request for cursor movement, comments, strings, indentation or typing
  ;; a plain variable. Ordinary typing is never blocked by static analysis.
  (unless (eq this-command 'soma-ty--handle-message)
    (soma-ty--clear-preview))
  (when (and (eq this-command 'self-insert-command)
             (soma-ty--path-p buffer-file-name)
             (not (nth 8 (syntax-ppss))))
    (let ((beg (car (soma-ty--bounds))))
      (when (and (eq (char-before beg) ?.) (>= (- (point) beg) 2))
        (setq soma-ty--preview-timer
              (run-with-idle-timer 0.25 nil #'soma-ty--preview-request
                                  (current-buffer) (buffer-chars-modified-tick) (point)))))))

(require 'eldoc)
(require 'flymake)

(defun soma-ty--coordinate (point)
  (save-excursion
    (goto-char point)
    (list :line (line-number-at-pos nil t)
          :column (1+ (- point (line-beginning-position))))))

(defun soma-ty--point (coordinate)
  (let ((line (plist-get coordinate :line)) (column (plist-get coordinate :column)))
    (unless (and (integerp line) (> line 0) (integerp column) (> column 0))
      (error "Invalid source position from ty"))
    (let ((point (soma-ty--position line column)))
      (unless (equal coordinate (soma-ty--coordinate point))
        (error "Source range no longer matches the buffer"))
      point)))

(defun soma-ty--flymake (report &rest _)
  (if (not (soma-ty--path-p buffer-file-name)) (funcall report nil)
    (soma-ty--request
     "diagnostics"
     (lambda (diagnostics)
       (save-restriction
         (widen)
         (funcall report
                  (mapcar
                   (lambda (item)
                     (let* ((range (plist-get item :range))
                            (beg (soma-ty--point (plist-get range :start)))
                            (end (soma-ty--point (plist-get range :end))))
                       (flymake-make-diagnostic
                        (current-buffer) beg end
                        (pcase (plist-get item :severity)
                          ((or 2 3) :error) (1 :warning) (_ :note))
                        (format "[%s] %s" (plist-get item :id) (plist-get item :message)))))
                   diagnostics))))
     nil t t nil nil (lambda (_) (funcall report nil)))))

(defvar-local soma-ty--eldoc-key nil)
(defvar-local soma-ty--eldoc-text nil)

(defun soma-ty--eldoc (callback &rest _)
  "Show the active signature in the echo area when point is inside a call."
  (when (and (soma-ty--path-p buffer-file-name)
             (not (active-minibuffer-window))
             (let ((state (syntax-ppss)))
               (and (not (nth 8 state)) (nth 1 state)
                    (eq (char-after (nth 1 state)) ?\())))
    (let ((key (cons (point) (buffer-chars-modified-tick))))
      (if (equal key soma-ty--eldoc-key)
          (when soma-ty--eldoc-text (funcall callback soma-ty--eldoc-text))
        (setq soma-ty--eldoc-key key soma-ty--eldoc-text nil)
        (soma-ty--request
         "signatureDetails"
         (lambda (help)
           (when-let* ((sig (nth (or (plist-get help :activeSignature) 0)
                                 (plist-get help :signatures)))
                       (label (plist-get sig :label)))
             (when-let* ((index (plist-get sig :activeParameter))
                         (parameter (nth index (plist-get sig :parameters)))
                         (name (plist-get parameter :label))
                         (start (string-match (regexp-quote name) label)))
               (add-face-text-property start (+ start (length name)) 'eldoc-highlight-function-argument nil label))
             (setq soma-ty--eldoc-text label)
             (funcall callback label)))
         nil nil t)
        t))))

(defun soma-ty--apply-edits (edits snapshot)
  "Apply all project EDITS to matching source buffers as one change group."
  (let ((by-file (make-hash-table :test #'equal)) group prepared committed)
    (dolist (edit edits)
      (push edit (gethash (plist-get edit :path) by-file)))
    (maphash
     (lambda (path changes)
       (let ((doc (cl-find path snapshot :test #'equal :key (lambda (d) (plist-get d :path)))))
         (unless (and doc (soma-ty--path-p path))
           (user-error "ty requested an edit outside the analyzed project"))
         (let ((buf (or (find-buffer-visiting path)
                        (and (file-exists-p path) (find-file-noselect path)))))
           (unless buf (user-error "File disappeared while ty was working: %s" path))
           (with-current-buffer buf
             (save-restriction
               (widen)
               (when (or buffer-read-only (not (verify-visited-file-modtime buf))
                         (not (equal (buffer-substring-no-properties (point-min) (point-max))
                                     (plist-get doc :text))))
                 (user-error "Source changed or became read-only: %s. Retry the edit" path))
               (let ((spans
                      (mapcar (lambda (edit)
                                (let ((range (plist-get edit :range)))
                                  (list (soma-ty--point (plist-get range :start))
                                        (soma-ty--point (plist-get range :end))
                                        (plist-get edit :text)))) changes))
                     (limit (point-max)))
                 ;; Replace text before inserting at the same starting point.
                 (setq spans (sort spans (lambda (a b) (if (= (car a) (car b))
                                                         (> (cadr a) (cadr b)) (> (car a) (car b))))))
                 (dolist (span spans)
                   (unless (<= (car span) (cadr span) limit) (error "Overlapping ty edits"))
                   (setq limit (car span)))
                 (push (cons buf spans) prepared)
                 (setq group (nconc group (prepare-change-group buf)))))))))
     by-file)
    (unwind-protect
        (progn
          (activate-change-group group)
          (dolist (item prepared)
            (with-current-buffer (car item)
              (save-restriction
                (widen)
                (save-excursion
                  (dolist (span (cdr item))
                    (goto-char (car span))
                    (delete-region (car span) (cadr span))
                    (insert (nth 2 span)))))))
          (setq committed t))
      (if committed (accept-change-group group) (cancel-change-group group)))
    (hash-table-count by-file)))

(defun soma-ty-rename (name)
  "Rename the Python symbol at point across the analyzed project.
All affected buffers remain available for inspection, saving and undo."
  (interactive (list (read-string "Rename Python symbol to: " nil nil (thing-at-point 'symbol t))))
  (let ((snapshot (soma-ty--snapshot t)))
    (soma-ty--request
     "rename"
     (lambda (edits)
       (if (null edits) (message "ty: no rename available at point")
         (let ((paths (delete-dups (mapcar (lambda (edit) (plist-get edit :path)) edits))))
           (when (or (not (cdr paths))
                     (y-or-n-p (format "Rename %d references across %s? " (length edits)
                                       (mapconcat #'file-name-nondirectory paths ", "))))
             (let ((current (soma-ty--snapshot t)))
               (unless (and (= (length current) (length snapshot))
                            (cl-every (lambda (doc) (cl-find doc current :test #'equal)) snapshot))
                 (user-error "Project source changed while ty was preparing this rename; retry")))
             (let ((count (soma-ty--apply-edits edits snapshot)))
               (message "ty: renamed %d occurrences in %d buffer%s; C-x s to save"
                        (length edits) count (if (= count 1) "" "s")))))))
     nil nil nil (list :newName name) snapshot)))

(defun soma-ty-auto-import ()
  "Complete the identifier at point and apply ty's suggested import."
  (interactive)
  (let* ((end (point)) (beg (car (soma-ty--bounds)))
         (prefix (buffer-substring-no-properties beg end))
         (snapshot (soma-ty--snapshot)) (path buffer-file-name))
    (when (or (= beg end) (eq (char-before beg) ?.) (nth 8 (syntax-ppss)))
      (user-error "Place point at the end of an unqualified Python name"))
    (soma-ty--request
     "autoImport"
     (lambda (items)
       (if (null items) (message "ty: no import matches %s" prefix)
         (let* ((choices (mapcar (lambda (item)
                                   (cons (format "%s — %s" (plist-get item :name)
                                                 (plist-get item :module)) item)) items))
                (choice (if (cdr choices)
                            (assoc (completing-read "Import: " choices nil t) choices)
                          (car choices)))
                (item (cdr choice))
                (edits (mapcar (lambda (edit) (plist-put edit :path path)) (plist-get item :edits))))
           (push (list :path path :range (list :start (soma-ty--coordinate beg)
                                               :end (soma-ty--coordinate end))
                       :text (plist-get item :name)) edits)
           (soma-ty--apply-edits edits snapshot)
           (message "ty: imported %s from %s" (plist-get item :name) (plist-get item :module)))))
     prefix nil nil nil snapshot)))

(defvar-local soma-ty--inlays nil)
(defvar-local soma-ty--inlay-timer nil)
(defvar-local soma-ty--inlay-key nil)
(defvar soma-ty-inlay-mode)

(defun soma-ty--clear-inlays ()
  (mapc #'delete-overlay soma-ty--inlays)
  (setq soma-ty--inlays nil)
  (when (timerp soma-ty--inlay-timer) (cancel-timer soma-ty--inlay-timer))
  (setq soma-ty--inlay-timer nil soma-ty--inlay-key nil))

(defun soma-ty--refresh-inlays (buf)
  (when-let* ((live (buffer-live-p buf)) (win (get-buffer-window buf t)))
    (with-current-buffer buf
      (when (and soma-ty-inlay-mode (soma-ty--path-p buffer-file-name))
        (let* ((start (window-start win)) (end (or (window-end win t) (point-max)))
               (key (list start end (buffer-chars-modified-tick))))
          (unless (equal key soma-ty--inlay-key)
            (setq soma-ty--inlay-key key)
            (soma-ty--request
             "inlayHints"
             (lambda (hints)
               (when (and soma-ty-inlay-mode (equal soma-ty--inlay-key key))
                 (mapc #'delete-overlay soma-ty--inlays)
                 (setq soma-ty--inlays nil)
                 (dolist (hint hints)
                   (let* ((at (soma-ty--point (plist-get hint :position)))
                          (overlay (make-overlay at at nil t t)))
                     (overlay-put overlay 'before-string
                                  (propertize (plist-get hint :label) 'face 'shadow))
                     (push overlay soma-ty--inlays)))))
             nil t t (list :start (soma-ty--coordinate start) :end (soma-ty--coordinate end)))))))))

(defun soma-ty--schedule-inlays (&rest _)
  (when (timerp soma-ty--inlay-timer) (cancel-timer soma-ty--inlay-timer))
  (setq soma-ty--inlay-timer (run-with-idle-timer 0.45 nil #'soma-ty--refresh-inlays (current-buffer))))

(define-minor-mode soma-ty-inlay-mode
  "Show inferred types and argument names in the visible Python source."
  :lighter " Inlay"
  (if soma-ty-inlay-mode
      (progn
        (add-hook 'after-change-functions #'soma-ty--schedule-inlays nil t)
        (add-hook 'window-scroll-functions #'soma-ty--schedule-inlays nil t)
        (add-hook 'kill-buffer-hook #'soma-ty--clear-inlays nil t)
        (soma-ty--schedule-inlays))
    (remove-hook 'after-change-functions #'soma-ty--schedule-inlays t)
    (remove-hook 'window-scroll-functions #'soma-ty--schedule-inlays t)
    (remove-hook 'kill-buffer-hook #'soma-ty--clear-inlays t)
    (soma-ty--clear-inlays)))

(defun soma-ty--setup ()
  (when (soma-ty--path-p buffer-file-name)
    (setq-local flymake-diagnostic-functions (list #'soma-ty--flymake)
                flymake-start-on-flymake-mode nil
                flymake-no-changes-timeout 1.0
                eldoc-documentation-functions (list #'soma-ty--eldoc))
    (flymake-mode 1)
    (eldoc-mode 1))
  (local-set-key (kbd "C-c C-n") #'soma-ty-rename)
  (local-set-key (kbd "C-c i") #'soma-ty-auto-import)
  (local-set-key (kbd "C-c C-v") #'soma-ty-inlay-mode)
  (add-hook 'completion-at-point-functions #'soma-ty--capf nil t)
  (add-hook 'post-command-hook #'soma-ty--post-command nil t)
  (add-hook 'kill-buffer-hook #'soma-ty--clear-preview nil t)
  (local-set-key (kbd "TAB") #'soma-ty-tab)
  (local-set-key (kbd "<tab>") #'soma-ty-tab)
  (local-set-key (kbd "C-M-i") #'soma-ty-complete)
  (local-set-key (kbd "C-c TAB") #'soma-ty-complete)
  (local-set-key (kbd "M-.") #'soma-ty-definition)
  (local-set-key (kbd "C-c C-d") #'soma-ty-hover)
  (local-set-key (kbd "C-c C-h") #'soma-ty-signature)
  (local-set-key (kbd "C-c C-k") #'soma-ty-check))
(add-hook 'python-mode-hook #'soma-ty--setup)
