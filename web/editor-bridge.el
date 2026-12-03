;;; editor-bridge.el --- Data replies from the local browser -*- lexical-binding: t; -*-
(require 'cl-lib)
(require 'json)
(defvar soma-editor--handlers nil)
(defvar soma-editor--pending nil)
(defvar soma-editor--timer nil)

(defun soma-editor-bind (type event handler &optional pending)
  "Deliver TYPE to HANDLER as (EVENT MESSAGE).
PENDING is an optional request table or predicate for fast polling."
  (setf (alist-get type soma-editor--handlers nil nil #'equal) (cons event handler))
  (when pending (cl-pushnew pending soma-editor--pending)))

(defun soma-editor--receive ()
  (when (> (file-attribute-size (file-attributes "/soma/editor/ready")) 0)
    (let ((coding-system-for-write 'utf-8-unix)
          (coding-system-for-read 'utf-8-unix)
          (write-region-inhibit-fsync t))
      (write-region "poll" nil "/soma/editor/poll" nil 'silent)
      (when-let* ((msg (with-temp-buffer
                         (insert-file-contents "/soma/editor/reply")
                         (goto-char (point-min))
                         (json-parse-buffer :object-type 'plist :array-type 'list
                                            :null-object nil :false-object nil)))
                  (handler (cdr (assoc (plist-get msg :type) soma-editor--handlers))))
        (funcall (cdr handler) (list (car handler) msg))))))

(defun soma-editor--active-p ()
  (cl-some (lambda (pending)
             (if (hash-table-p pending) (> (hash-table-count pending) 0) (funcall pending)))
           soma-editor--pending))

(defun soma-editor--poll ()
  (if (soma-editor--active-p)
      (soma-editor--receive)
    (cancel-timer soma-editor--timer)
    (setq soma-editor--timer nil)))

(defvar soma-editor--listen-timer nil)
(defun soma-editor-listen ()
  "Receive page actions while no editor request is outstanding."
  (unless soma-editor--listen-timer
    (setq soma-editor--listen-timer
          (run-at-time 0.2 0.25 (lambda ()
                                  (unless soma-editor--timer (soma-editor--receive)))))))

(defun soma-editor--await (&rest _)
  ;; Check once before sending: warm workers can reply immediately. During an
  ;; active session drain continued/stopped and inspection events promptly.
  (when (and (not soma-editor--timer) (soma-editor--active-p))
    (setq soma-editor--timer (run-at-time 0.03 0.065 #'soma-editor--poll))))

(advice-add 'soma--send :before #'soma-editor--await)
