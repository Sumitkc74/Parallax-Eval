import 'dart:async';

import 'api_resilience.dart';

/// Converts exceptions into plain-English messages for readers.
///
/// Raw exception text (`TimeoutException after 0:00:30...`,
/// socket errors, `Exception: ...`) must never reach the UI.
/// Messages the API layer already phrased for humans
/// ("Loading experiments failed (HTTP 503): ...") pass through
/// with the `Exception:` wrapper stripped.
class AppErrorHandler {
  static String toHumanReadable(Object error, {String? actionContext}) {
    final base = _baseMessage(error);
    if (actionContext != null && actionContext.isNotEmpty) {
      // Avoid "Loading X: Loading X failed ..." duplication when
      // the API message already names the action.
      if (base.toLowerCase().startsWith(actionContext.toLowerCase())) {
        return base;
      }
      return '$actionContext: $base';
    }
    return base;
  }

  static String _baseMessage(Object error) {
    // Already classified by the API layer (waking vs unavailable,
    // retries exhausted): its message is the plain-English one.
    if (error is ApiFailure) return error.message;
    if (error is TimeoutException) {
      return 'The request timed out — the server may be waking '
          'up or busy. Please try again in a moment.';
    }
    var text = error.toString().trim();
    // Strip Dart wrapper prefixes.
    for (final prefix in const [
      'Exception: ',
      'StateError: ',
      'FormatException: ',
    ]) {
      if (text.startsWith(prefix)) {
        text = text.substring(prefix.length).trim();
        break;
      }
    }
    final lower = text.toLowerCase();
    if (lower.contains('socketexception') ||
        lower.contains('clientexception') ||
        lower.contains('failed host lookup') ||
        lower.contains('connection refused') ||
        lower.contains('connection closed') ||
        lower.contains('network is unreachable')) {
      return 'Could not reach the server — it appears to be '
          'unavailable. Check your connection and try again.';
    }
    if (lower.contains('timeoutexception') || lower.contains('timed out')) {
      return 'The request timed out — the server may be waking '
          'up or busy. Please try again in a moment.';
    }
    if (text.isEmpty) return 'Something went wrong. Please try again.';
    // Cap runaway payloads; the API layer already truncates its
    // own detail, this guards anything else.
    if (text.length > 300) text = '${text.substring(0, 300)}…';
    return text;
  }
}
