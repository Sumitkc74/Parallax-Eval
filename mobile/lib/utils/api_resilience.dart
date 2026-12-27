import 'dart:async';

/// Pure retry / failure-classification / stale-cache logic for the
/// API layer. Kept free of HTTP and Flutter so it is unit-testable
/// with fakes; [ApiService] wires it to real requests.
///
/// Retry rule: idempotent GETs only. POSTs (experiment creation,
/// the capped real mini-run, red-team, inspector) are never
/// auto-retried — a retry could double-spend AI quota or create a
/// duplicate run. Polling GETs and file downloads opt out too: the
/// next poll tick is the retry, and re-downloading a large export
/// on a gateway error helps nobody.

/// Why a request failed, in terms a reader can act on.
enum ApiFailureKind {
  /// Timed out / gateway still coming up: the (free-tier) server is
  /// probably waking from sleep. Retrying is worthwhile.
  waking,

  /// Connection refused / unreachable / 5xx after retries: the
  /// engine is unavailable right now.
  unavailable,

  /// 4xx and everything else: retrying unchanged will not help.
  other,
}

/// A classified API failure with a plain-English [message].
/// [AppErrorHandler] surfaces [message] as-is.
class ApiFailure implements Exception {
  final ApiFailureKind kind;
  final String message;
  final int? statusCode;

  const ApiFailure(this.kind, this.message, {this.statusCode});

  @override
  String toString() => message;
}

/// Bounded GET retry policy: at most [maxAttempts] attempts, with
/// escalating per-attempt timeouts (a waking server gets a longer
/// window on each try instead of one long hang) and capped
/// exponential backoff between attempts.
class GetRetryPolicy {
  final int maxAttempts;
  final List<Duration> attemptTimeouts;
  final Duration initialBackoff;
  final Duration maxBackoff;

  const GetRetryPolicy({
    this.maxAttempts = 3,
    this.attemptTimeouts = const [
      Duration(seconds: 10),
      Duration(seconds: 20),
      Duration(seconds: 30),
    ],
    this.initialBackoff = const Duration(milliseconds: 600),
    this.maxBackoff = const Duration(seconds: 2),
  });

  /// Timeout for 0-based [attempt]; the last entry repeats.
  Duration timeoutForAttempt(int attempt) => attemptTimeouts[
      attempt < attemptTimeouts.length ? attempt : attemptTimeouts.length - 1];

  /// Backoff before retry number [retry] (1-based: the wait after
  /// the first failure is retry 1). Doubles, capped at [maxBackoff].
  Duration backoffForRetry(int retry) {
    var ms = initialBackoff.inMilliseconds << (retry - 1);
    if (ms > maxBackoff.inMilliseconds) ms = maxBackoff.inMilliseconds;
    return Duration(milliseconds: ms);
  }
}

/// Gateway/server statuses worth retrying on a GET. 501 is a real
/// "not implemented" and 429 is a rate limit — neither improves by
/// immediately asking again.
bool isRetryableStatus(int statusCode) =>
    statusCode == 500 ||
    statusCode == 502 ||
    statusCode == 503 ||
    statusCode == 504;

/// Whether [error] is a transient transport failure worth retrying
/// on a GET (timeout, refused/closed/unreachable, DNS, or the
/// `http` package's ClientException wrapper around those).
bool isRetryableTransportError(Object error) {
  if (error is TimeoutException) return true;
  final lower = error.toString().toLowerCase();
  return lower.contains('socketexception') ||
      lower.contains('clientexception') ||
      lower.contains('failed host lookup') ||
      lower.contains('connection refused') ||
      lower.contains('connection closed') ||
      lower.contains('connection reset') ||
      lower.contains('network is unreachable') ||
      lower.contains('timed out');
}

/// Classify a final failure. [attemptsMade] > 1 means retries are
/// exhausted, which is what turns a 5xx/refused into "unavailable"
/// rather than "waking, retrying".
ApiFailure classifyFailure({
  Object? error,
  int? statusCode,
  required int attemptsMade,
}) {
  final retried = attemptsMade > 1;
  if (error is TimeoutException ||
      (error != null && error.toString().toLowerCase().contains('timed out'))) {
    return ApiFailure(
      ApiFailureKind.waking,
      retried
          ? 'The server is still waking up — it did not answer after '
              'retrying. Give it a minute, then try again. The '
              'research pages still work meanwhile.'
          : 'The request timed out — the server may be waking up. '
              'Please try again in a moment.',
      statusCode: statusCode,
    );
  }
  if (statusCode != null && statusCode >= 500) {
    return ApiFailure(
      ApiFailureKind.unavailable,
      'The evaluation engine is unavailable right now '
      '(HTTP $statusCode${retried ? ' after retrying' : ''}). '
      'Published research pages still work; try again in a minute.',
      statusCode: statusCode,
    );
  }
  if (error != null && isRetryableTransportError(error)) {
    return ApiFailure(
      ApiFailureKind.unavailable,
      retried
          ? 'Could not reach the evaluation engine after retrying — '
              'it appears to be unavailable. Published research '
              'pages still work; try again in a minute.'
          : 'Could not reach the server. Check your connection and '
              'try again.',
      statusCode: statusCode,
    );
  }
  return ApiFailure(
    ApiFailureKind.other,
    'Something went wrong. Please try again.',
    statusCode: statusCode,
  );
}

/// Notice shown while a GET retry is in flight.
const String serverWakingNotice = 'Server waking, retrying…';

/// Runs [attempt] (one GET try, given its per-attempt timeout)
/// under [policy]. [isRetryableResult] decides whether a returned
/// value (e.g. a 503 response) should be retried; the final value
/// is returned as-is so callers keep their status handling.
/// Transport errors are rethrown after the last attempt.
/// [onRetry] fires before each backoff wait (for a waking notice).
/// [sleep] is injectable for tests.
Future<T> withGetRetry<T>(
  Future<T> Function(Duration timeout) attempt, {
  required bool Function(T result) isRetryableResult,
  GetRetryPolicy policy = const GetRetryPolicy(),
  void Function(int nextAttempt)? onRetry,
  Future<void> Function(Duration delay)? sleep,
}) async {
  final wait = sleep ?? Future.delayed;
  for (var i = 0; i < policy.maxAttempts; i++) {
    final last = i == policy.maxAttempts - 1;
    try {
      final result = await attempt(policy.timeoutForAttempt(i));
      if (last || !isRetryableResult(result)) return result;
    } catch (e) {
      if (last || !isRetryableTransportError(e)) rethrow;
    }
    onRetry?.call(i + 2);
    await wait(policy.backoffForRetry(i + 1));
  }
  throw StateError('unreachable: retry loop always returns or throws');
}

/// One cached value plus when it was fetched, so stale data can be
/// labelled with its age instead of passed off as fresh.
class CachedValue<T> {
  final T value;
  final DateTime fetchedAt;
  const CachedValue(this.value, this.fetchedAt);
}

/// In-memory cache for stable published data (the experiments /
/// benchmark list). Nothing is persisted and nothing is invented:
/// a fallback only ever returns a value a real fetch produced,
/// together with its fetch time for a stale label.
class StaleCache<T> {
  CachedValue<T>? _entry;

  CachedValue<T>? get entry => _entry;
  bool get hasValue => _entry != null;

  void store(T value, {DateTime? at}) {
    _entry = CachedValue(value, at ?? DateTime.now());
  }

  void clear() => _entry = null;

  /// Fetches fresh; on a transient failure (waking/unavailable —
  /// never on a 4xx, which would mask a config/auth problem)
  /// returns the cached value and reports its fetch time via
  /// [onStale]. With no cache, the failure propagates.
  Future<T> fetchWithStaleFallback(
    Future<T> Function() fetch, {
    void Function(DateTime fetchedAt)? onStale,
    void Function()? onFresh,
  }) async {
    try {
      final value = await fetch();
      store(value);
      onFresh?.call();
      return value;
    } catch (e) {
      final cached = _entry;
      final transient = e is ApiFailure
          ? e.kind != ApiFailureKind.other
          : isRetryableTransportError(e);
      if (cached != null && transient) {
        onStale?.call(cached.fetchedAt);
        return cached.value;
      }
      rethrow;
    }
  }
}
