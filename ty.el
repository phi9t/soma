;;; ty.el --- Browser-local Python language services -*- lexical-binding: t; -*-
(require 'cl-lib)
(require 'json)
(require 'xref)
(require 'subr-x)
(defvar soma-ty--sequence 0)
(defvar soma-ty--pending (make-hash-table :test #'eql))
(defvar-local soma-ty--completion-cache nil)
(defconst soma-ty--end "\e[7778~")
(defconst soma-ty--root "/home/user/")

(defun soma-ty--path-p (path)
  (and (stringp path)
       (string-prefix-p soma-ty--root (expand-file-name path))
       (string-match-p "\\.pyi?\\'" path)
       (not (file-remote-p path))))

(defun soma-ty--snapshot ()
  "Bounded snapshot of active and open Python buffers, plus saved project files."
  (let ((files nil) (seen (make-hash-table :test #'equal))
        (budget 300000) (count 0))
    (cl-labels ((add (path contents)
                  (when (and (soma-ty--path-p path)
                             (not (gethash path seen))
                             (< count 64)
                             (<= (length contents) budget))
                    (puthash path t seen)
                    (cl-incf count)
                    (cl-decf budget (length contents))
                    (push (list :path path :text contents) files)))
                (from-buffer (buf)
                  (with-current-buffer buf
                    (when (soma-ty--path-p buffer-file-name)
                      (save-restriction
                        (widen)
                        (add buffer-file-name
                             (buffer-substring-no-properties (point-min) (point-max))))))))
      (from-buffer (current-buffer))
      (unless files (user-error "Open a Python file under /home/user (maximum 300k characters)"))
      (dolist (buf (buffer-list)) (from-buffer buf))
      (let ((dirs (list soma-ty--root)) (visited 0))
        (while (and dirs (< count 64) (> budget 0) (< visited 128))
          (let ((dir (pop dirs)))
            (cl-incf visited)
            (dolist (path (ignore-errors (directory-files dir t)))
              (unless (string-prefix-p "." (file-name-nondirectory path))
                (cond ((file-symlink-p path) nil)
                      ((file-directory-p path) (push path dirs))
                      ((and (soma-ty--path-p path) (not (gethash path seen))
                            (< count 64) (file-regular-p path)
                            (<= (file-attribute-size (file-attributes path)) (min budget 64000)))
                       (with-temp-buffer
                         (insert-file-contents path)
                         (add path (buffer-string)))))))))))
    (vconcat (nreverse files))))

(defun soma-ty--position (line column)
  "Return buffer position for ty's one-based Unicode code-point coordinates."
  (save-excursion
    (save-restriction
      (widen)
      (goto-char (point-min))
      (forward-line (max 0 (1- line)))
      (min (line-end-position) (+ (point) (max 0 (1- column)))))))

(defun soma-ty--request (operation callback &optional prefix ignore-point quiet)
  (unless (soma-ty--path-p buffer-file-name)
    (user-error "Save the Python file under /home/user first"))
  (let* ((id (cl-incf soma-ty--sequence))
         (buf (current-buffer)) (tick (buffer-chars-modified-tick)) (pos (point))
         (line (line-number-at-pos nil t))
         (column (1+ (- (point) (line-beginning-position))))
         (files (soma-ty--snapshot)))
    (maphash (lambda (key item)
               (when (and (eq buf (plist-get item :buffer))
                          (equal operation (plist-get item :operation)))
                 (remhash key soma-ty--pending)))
             soma-ty--pending)
    (puthash id (list :buffer buf :tick tick :point pos :ignore-point ignore-point
                      :operation operation :callback callback) soma-ty--pending)
    (run-at-time 30 nil
                 (lambda () (when (gethash id soma-ty--pending)
                              (remhash id soma-ty--pending)
                              (message "ty: request expired"))))
    (soma--send (list :type "ty-request" :id id :operation operation
                      :path buffer-file-name :files files :line line :column column
                      :prefix (or prefix "")))
    (unless (or ignore-point quiet) (message "ty: %s…" operation))))

(defun soma-ty--read-message (_prompt)
  "Decode a bounded data-only response frame from the local page."
  (condition-case nil
      (with-temp-buffer
        (set-buffer-multibyte nil)
        (let ((done nil) (n (length soma-ty--end)))
          (while (not done)
            (let ((ch (read-event nil nil 5)))
              (unless (and (characterp ch) (< (buffer-size) 26000))
                (error "Incomplete ty response"))
              (insert ch)
              (when (and (>= (buffer-size) n)
                         (string= soma-ty--end (buffer-substring (- (point) n) (point))))
                (delete-region (- (point) n) (point))
                (setq done t)))))
        (vector (list 'soma-ty-message
                      (json-parse-string (decode-coding-string
                                         (base64-decode-string (buffer-string)) 'utf-8)
                                         :object-type 'plist :array-type 'list
                                         :null-object nil :false-object nil))))
    (error [])))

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
                  (message "ty: %s" err)
                (funcall (plist-get req :callback) (plist-get msg :result))))))))))
(define-key input-decode-map "\e[7777~" #'soma-ty--read-message)
(global-set-key [soma-ty-message] #'soma-ty--handle-message)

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

(defun soma-ty--setup ()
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
