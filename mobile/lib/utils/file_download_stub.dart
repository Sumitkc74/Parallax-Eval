import 'dart:typed_data';

/// Non-web: no browser download is available. Returns false so
/// the caller can offer a clipboard copy (text formats) or a
/// plain-English explanation (binary formats).
bool downloadBytes({
  required String filename,
  required Uint8List bytes,
  required String mimeType,
}) =>
    false;
