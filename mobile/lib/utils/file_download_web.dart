// @dart = 3.3
import 'dart:js_interop';
import 'dart:typed_data';

@JS('Blob')
extension type _Blob._(JSObject _) implements JSObject {
  external factory _Blob(JSArray<JSUint8Array> parts, _BlobOptions options);
}

@JS()
@anonymous
extension type _BlobOptions._(JSObject _) implements JSObject {
  external factory _BlobOptions({String type});
}

@JS('URL')
extension type _ObjectUrl._(JSObject _) implements JSObject {
  external static String createObjectURL(_Blob blob);
  external static void revokeObjectURL(String url);
}

@JS('document')
external _Document get _document;

extension type _Document._(JSObject _) implements JSObject {
  external _AnchorElement createElement(String tagName);
  external _Element get body;
}

extension type _Element._(JSObject _) implements JSObject {
  external void appendChild(JSObject child);
}

extension type _AnchorElement._(JSObject _) implements JSObject {
  external set href(String value);
  external set download(String value);
  external void click();
  external void remove();
}

/// Web: save [bytes] as a downloaded file named [filename].
/// Returns true once the browser download has been triggered.
bool downloadBytes({
  required String filename,
  required Uint8List bytes,
  required String mimeType,
}) {
  final blob = _Blob(
    <JSUint8Array>[bytes.toJS].toJS,
    _BlobOptions(type: mimeType),
  );
  final url = _ObjectUrl.createObjectURL(blob);
  final anchor = _document.createElement('a')
    ..href = url
    ..download = filename;
  _document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  _ObjectUrl.revokeObjectURL(url);
  return true;
}
