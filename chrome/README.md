# Optional Chrome DevTools companion

No host permissions, background capture, authentication, or server. In
chrome://extensions enable developer mode and load this directory as an
unpacked extension. Open DevTools on a page, select the Soma panel, and
explicitly export sanitized request metadata. Import the HAR in Soma's HTTP
workbench. Requests made before DevTools was opened may not be included.
The export intentionally strips all query parameters and bodies, plus common
secret headers; URL paths and nonstandard headers can still contain secrets.
Review files before sharing. This is not a full network debugger and does not
bypass CORS in Soma. No automatically transmitted data.

