;;; Soma's frozen profile for Doom 2.2.4 / GNU Emacs 30.2 -*- lexical-binding: t; -*-
;; Loaded by upstream doom-initialize during early-init. Doom's regular init
;; then runs doom-startup-functions with the active profile.
(require 'doom-profiles)
(require 'doom-modules)
(setq doom-profile (make-doom-profile :name "_default" :ref "0" :root doom-emacs-dir))
(setq doom-modules (make-hash-table :test 'equal))
(doom-module--put '(:tools . soma) :path (doom-emacs-dir "modules/tools/soma/"))

;; These pure-Lisp libraries supply the callbacks Doom uses in its TTY UI.
(dolist (library '(files buffers ui text themes))
  (doom-require 'doom-lib library))
(defvar doom-disabled-packages nil)
(defvar doom-localleader-key "C-c m")
(add-to-list 'load-path "/soma/themes")
(add-to-list 'custom-theme-load-path "/soma/themes")

(defun soma-doom-startup (_profile)
  (with-doom-context '(module config)
    (with-doom-module '(:tools . soma)
      (doom-load (doom-module-expand-path '(:tools . soma) "config.el")))))
(add-hook 'doom-startup-functions #'soma-doom-startup 80)
