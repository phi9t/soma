;;; Soma browser workbench -*- lexical-binding: t; -*-
(require 'cl-lib)
(require 'json)
(require 'python)

(setq inhibit-startup-screen t
      make-backup-files t
      auto-save-default t
      python-indent-offset 4
      python-indent-guess-indent-offset-verbose nil
      ring-bell-function #'ignore
      completion-cycle-threshold 3
      tab-always-indent 'complete
      completion-styles '(flex basic))
(menu-bar-mode -1)
(global-hl-line-mode 1)
(show-paren-mode 1)
(column-number-mode 1)
(global-font-lock-mode 1)
(add-hook 'python-mode-hook #'display-line-numbers-mode)

(defun soma--send (data)
  (send-string-to-terminal
   (concat "\e]7777;"
           (base64-encode-string (encode-coding-string (json-serialize data) 'utf-8) t)
           "\a")))

(defun soma--evaluate (beg end kind)
  (soma--send (list :type "eval" :kind kind
                    :file (or (buffer-file-name) (buffer-name))
                    :line (line-number-at-pos beg t) :revision (soma-debug--remember)
                    :code (buffer-substring-no-properties beg end))))

(defun soma-eval-region (beg end)
  "Evaluate the active Python region without moving point."
  (interactive (if (use-region-p) (list (region-beginning) (region-end))
                 (user-error "Select Python code first")))
  (soma--evaluate beg end "region"))

(defun soma-eval-buffer ()
  "Evaluate the current Python buffer."
  (interactive)
  (save-restriction
    (widen)
    (soma--evaluate (point-min) (point-max) "buffer")))

(defun soma-eval-buffer-or-region ()
  "Evaluate the active region, or the entire buffer."
  (interactive)
  (if (use-region-p) (soma-eval-region (region-beginning) (region-end))
    (soma-eval-buffer)))

(defun soma-eval-defun ()
  "Send the definition at point using python.el's native bounds and decorators."
  (interactive)
  (cl-letf (((symbol-function 'python-shell-send-region)
             (lambda (beg end &rest _) (soma--evaluate beg end "definition"))))
    (python-shell-send-defun)))

(defun soma-focus-repl ()
  "Focus the browser REPL for this editor's Python session."
  (interactive)
  (soma--send '(:type "focus-repl")))

(define-key python-mode-map (kbd "C-c C-c") #'soma-eval-buffer-or-region)
(define-key python-mode-map (kbd "C-c C-r") #'soma-eval-region)
(define-key python-mode-map (kbd "C-M-x") #'soma-eval-defun)
(define-key python-mode-map (kbd "C-c C-f") #'soma-eval-defun)
(define-key python-mode-map (kbd "C-c C-z") #'soma-focus-repl)

(load "/soma/doom/modules/tools/soma/editor-bridge.el" nil t)
(load "/soma/doom/modules/tools/soma/ty.el" nil t)
(load "/soma/doom/modules/tools/soma/soma-org.el" nil t)
(load "/soma/doom/modules/tools/soma/soma-debug.el" nil t)

(with-eval-after-load 'eglot
  (load "/soma/doom/modules/tools/soma/soma-eglot.el" nil t))

(defun soma-ty-eglot ()
  "Start Eglot with the browser-local ty server."
  (interactive)
  (require 'eglot)
  (soma-eglot-connect))

(defun soma-open-workbench ()
  "Open the persistent scratch file and report the editor that actually booted."
  (setq default-directory "/home/user/")
  (load-theme 'doom-one t)
  (let ((file (expand-file-name "experiment.py")))
    (unless (file-exists-p file)
      (with-temp-file file
        (insert "# C-c C-c runs the selection or buffer. C-c C-z opens Python.\n"
                "import numpy as np\n\n"
                "x = np.linspace(0, 4*np.pi, 400)\n"
                "y = np.sin(x)\n"
                "plot(x, y, title='Sine wave')\n"
                "y.shape\n\n"
                "# Try in the REPL: surface(np.outer(y[::8], y[::8]), title='Wave field')\n")))
    (find-file file))
  (soma-editor-listen)
  (soma--send (list :type "ready" :emacs emacs-version
                    :theme (symbol-name (car custom-enabled-themes))
                    :doom (if (featurep 'doom-emacs) (doom-version) :null)
                    :module (if (and (featurep 'doom-emacs) (eval '(modulep! :tools soma))) t :false)
                    :profile (if (and (featurep 'doom-emacs) (doom-profile-p doom-profile)) t :false)
                    :forward (symbol-name (key-binding (kbd "C-f")))
                    :evil (if (bound-and-true-p evil-local-mode) t :false))))
