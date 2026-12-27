/// Saving downloaded bytes as a file, web-safely.
///
/// On web this triggers a real browser download (Blob + temporary
/// anchor). Off-web it returns false and the caller falls back to
/// copying text exports to the clipboard / explaining that a
/// binary file cannot be saved here. Conditional import keeps
/// `dart:js_interop` out of non-web builds; no extra package is
/// needed.
export 'file_download_stub.dart'
    if (dart.library.js_interop) 'file_download_web.dart';
