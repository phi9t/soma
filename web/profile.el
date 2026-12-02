;;; Lean browser Emacs profile -*- lexical-binding: t; -*-
(require 'json)
(require 'python)
(setq inhibit-startup-screen t
      make-backup-files t
      auto-save-default t
      python-indent-offset 4
      ring-bell-function #'ignore
      completion-cycle-threshold 3
      tab-always-indent 'complete
      completion-styles '(flex basic)
      display-line-numbers-type 'relative)
(menu-bar-mode -1)
(global-hl-line-mode 1)
(show-paren-mode 1)
(column-number-mode 1)
(global-font-lock-mode 1)
(add-hook 'python-mode-hook #'display-line-numbers-mode)
(defun emacs-lab--send (data)
  (send-string-to-terminal
   (concat "\e]7777;"
           (base64-encode-string
            (encode-coding-string (json-serialize data) 'utf-8) t)
           "\a")))
(defun emacs-lab--eval (beg end)
  (emacs-lab--send
   (list :type "eval" :code (buffer-substring-no-properties beg end)
         :file (or (buffer-file-name) (buffer-name))))
  (message "Sent to local Python kernel"))
(defun emacs-lab-eval-buffer-or-region ()
  (interactive)
  (if (use-region-p)
      (emacs-lab--eval (region-beginning) (region-end))
    (emacs-lab--eval (point-min) (point-max))))
(defun emacs-lab-eval-region (beg end)
  (interactive "r")
  (emacs-lab--eval beg end))
(defun emacs-lab-eval-defun ()
  (interactive)
  (save-excursion
    (mark-defun)
    (emacs-lab--eval (region-beginning) (region-end))
    (deactivate-mark)))
(define-key python-mode-map (kbd "C-c C-c") #'emacs-lab-eval-buffer-or-region)
(define-key python-mode-map (kbd "C-c C-r") #'emacs-lab-eval-region)
(define-key python-mode-map (kbd "C-M-x") #'emacs-lab-eval-defun)
(setq default-directory "/home/user/")
(let ((file "/home/user/experiment.py"))
  (unless (file-exists-p file)
    (with-temp-file file
      (insert "# C-c C-c evaluates this buffer in the local NumPy kernel\n"
              "import numpy as np\n\n"
              "x = np.linspace(0, 4*np.pi, 400)\n"
              "y = np.sin(x)\n"
              "plot(x, y, title='Sine wave')\n"
              "y.shape\n")))
  (find-file file))
(emacs-lab--send (list :type "ready" :theme (if (memq 'doom-one custom-enabled-themes) "doom-one" "fallback")))

