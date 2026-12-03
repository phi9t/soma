;;; soma-eglot.el --- Eglot connection to the local ty worker -*- lexical-binding: t; -*-
(eval-when-compile (require 'eglot))

(defvar soma-eglot--sequence 0)

(defclass soma-eglot-server (eglot-lsp-server)
  ((session :initform (cl-incf soma-eglot--sequence) :reader soma-eglot--session)
   (timer :initform nil :accessor soma-eglot--timer)
   (pending :initform 0 :accessor soma-eglot--pending)))

(defun soma-eglot--write (data)
  (let ((coding-system-for-write 'utf-8-unix)
        (write-region-inhibit-fsync t))
    (write-region (jsonrpc--json-encode data) nil "/soma/eglot/send" nil 'silent)))

(defconst soma-eglot--sources "/soma/eglot/sources/")

(defun soma-eglot--library-excerpt (params)
  (let ((path (expand-file-name (plist-get params :path)))
        (text (plist-get params :text)))
    (when (and (string-prefix-p soma-eglot--sources path) (stringp text))
      (make-directory (file-name-directory path) t)
      (unless (file-exists-p path)
        (with-temp-file path (insert text))))))

(defun soma-eglot--read-only-source ()
  (when (and buffer-file-name (string-prefix-p soma-eglot--sources buffer-file-name))
    (setq buffer-read-only t)
    (setq-local eglot-stay-out-of '(xref flymake eldoc))))

(add-hook 'find-file-hook #'soma-eglot--read-only-source)

(defun soma-eglot--poll (server)
  (when (> (soma-eglot--pending server) 0)
    (soma-eglot--write (list :session (soma-eglot--session server) :poll t))
    (let ((batch (with-temp-buffer
                   (insert-file-contents "/soma/eglot/receive")
                   (goto-char (point-min))
                   (jsonrpc--json-read))))
      (cl-decf (soma-eglot--pending server) (plist-get batch :acknowledgements))
      (when (zerop (soma-eglot--pending server))
        (cancel-timer (soma-eglot--timer server))
        (setf (soma-eglot--timer server) nil))
      ;; A synchronous jsonrpc continuation may exit its timer non-locally.
      ;; Give every message its own callback so later replies still arrive.
      (seq-doseq (message (plist-get batch :messages))
        (if (equal (plist-get message :method) "soma/libraryExcerpt")
            (soma-eglot--library-excerpt (plist-get message :params))
          (run-at-time 0 nil #'jsonrpc-connection-receive server message))))))

(defun soma-eglot--saved-source (uri)
  (let ((path (eglot-uri-to-path uri)))
    (if (and (soma-ty--path-p path) (file-regular-p path)
             (<= (file-attribute-size (file-attributes path)) 64000))
        (vector (list :path path :text (with-temp-buffer
                                        (insert-file-contents path)
                                        (buffer-string))))
      [])))

(cl-defmethod jsonrpc-connection-send ((server soma-eglot-server) &rest args
                                      &key id method &allow-other-keys)
  (let* ((name (and method (string-remove-prefix ":" (format "%s" method))))
         (kind (cond ((plist-member args :result) 'reply)
                     ((plist-member args :error) 'reply)
                     (id 'request) (t 'notification)))
         (message (jsonrpc-convert-to-endpoint server
                    (if name (plist-put args :method name) args) kind))
         (snapshot (cond ((equal name "textDocument/didClose")
                          (soma-eglot--saved-source
                           (plist-get (plist-get (plist-get args :params) :textDocument) :uri)))
                         ((and (member name '("textDocument/didOpen" "textDocument/rename"))
                               (soma-ty--path-p buffer-file-name))
                          (soma-ty--snapshot (equal name "textDocument/rename"))))))
    (soma-eglot--write (list :session (soma-eglot--session server)
                             :message message :files snapshot))
    (cl-incf (soma-eglot--pending server))
    (unless (soma-eglot--timer server)
      (setf (soma-eglot--timer server)
            (run-at-time 0.05 0.08 #'soma-eglot--poll server)))
    (jsonrpc--event server 'client :kind kind :message args :foreign-message message)))

(cl-defmethod jsonrpc-shutdown :before ((server soma-eglot-server) &rest _)
  (when (timerp (soma-eglot--timer server)) (cancel-timer (soma-eglot--timer server)))
  (setf (soma-eglot--pending server) 0)
  (soma-eglot--write (list :session (soma-eglot--session server) :close t)))

(defun soma-eglot--start-diagnostics ()
  ;; The default Soma backend starts on the first edit. When Eglot takes over
  ;; an already-open buffer, register its reporter before didOpen replies.
  (when (and (eglot-managed-p) flymake-mode
             (object-of-class-p (eglot-current-server) 'soma-eglot-server))
    (flymake-start nil t)))

(add-hook 'eglot-managed-mode-hook #'soma-eglot--start-diagnostics)

(defun soma-eglot--pipe ()
  ;; Eglot uses an Emacs process object to manage the connection lifetime.
  ;; jsonrpc-connection-send above transports the data through shared memory.
  (make-pipe-process :name "Soma ty" :noquery t))

(add-to-list 'eglot-server-programs
             '(python-mode . (soma-eglot-server :process soma-eglot--pipe)))

(defun soma-eglot-connect ()
  "Connect Eglot to this browser's ty worker for the Soma workspace."
  (interactive)
  (unless (soma-ty--path-p buffer-file-name) (user-error "Open a workspace Python file first"))
  (if (eglot-current-server)
      (message "Eglot is connected")
    (let ((eglot-sync-connect nil))
      (eglot '(python-mode) (eglot--current-project) 'soma-eglot-server
             '(:process soma-eglot--pipe) '("python")))))

(provide 'soma-eglot)
