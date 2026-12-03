;;; editor-bridge.el --- Data replies from the local browser -*- lexical-binding: t; -*-
(require 'cl-lib)
(require 'json)
(defvar soma-editor--handlers nil)
(defvar soma-editor--pending nil)
(defvar soma-editor--timer nil)

(defun soma-editor-bind (type event handler pending)
  "Deliver TYPE to HANDLER as (EVENT MESSAGE) while PENDING has requests."
  (setf (alist-get type soma-editor--handlers nil nil #'equal) (cons event handler))
  (cl-pushnew pending soma-editor--pending))

(defun soma-editor--poll ()
  (if (cl-some (lambda (table) (> (hash-table-count table) 0)) soma-editor--pending)
      (let ((coding-system-for-write 'utf-8-unix)
            (coding-system-for-read 'utf-8-unix)
            (write-region-inhibit-fsync t))
        (write-region "poll" nil "/soma/editor/poll" nil 'silent)
        (when-let* ((msg (with-temp-buffer
                           (insert-file-contents "/soma/editor/reply")
                           (unless (zerop (buffer-size))
                             (goto-char (point-min))
                             (json-parse-buffer :object-type 'plist :array-type 'list
                                                :null-object nil :false-object nil))))
                    (handler (cdr (assoc (plist-get msg :type) soma-editor--handlers))))
          (funcall (cdr handler) (list (car handler) msg))))
    (cancel-timer soma-editor--timer)
    (setq soma-editor--timer nil)))

(defun soma-editor--await (message)
  ;; Register before sending; the first result can arrive immediately from a warm worker.
  (when (and (not soma-editor--timer)
             (or (equal (plist-get message :type) "ty-request") (plist-get message :orgId)))
    (setq soma-editor--timer (run-at-time 0.05 0.12 #'soma-editor--poll))))

(advice-add 'soma--send :before #'soma-editor--await)
