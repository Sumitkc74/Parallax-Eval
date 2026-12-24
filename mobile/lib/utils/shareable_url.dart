import 'package:flutter/services.dart';

/// Shareable-URL state: selected tabs/filters live in query
/// parameters so a copied link reopens the same view.
///
/// [buildShareablePath] omits null/empty values and values equal
/// to their default, keeping plain links plain. Parsing helpers
/// validate against an allow-list / range, so a hand-edited URL
/// degrades to the default view instead of crashing a screen.
String buildShareablePath(
  String path,
  Map<String, String?> params, {
  Map<String, String> defaults = const {},
}) {
  final kept = <String, String>{};
  params.forEach((key, value) {
    if (value == null || value.isEmpty) return;
    if (defaults[key] == value) return;
    kept[key] = value;
  });
  if (kept.isEmpty) return path;
  return Uri(path: path, queryParameters: kept).toString();
}

/// Value only when it is one of [allowed]; otherwise [fallback].
String queryChoice(
  Map<String, String> query,
  String key,
  Set<String> allowed,
  String fallback,
) {
  final value = query[key];
  return (value != null && allowed.contains(value)) ? value : fallback;
}

/// Integer clamped to [min]..[max]; unparseable/missing -> [fallback].
int queryInt(
  Map<String, String> query,
  String key, {
  required int fallback,
  required int min,
  required int max,
}) {
  final parsed = int.tryParse(query[key] ?? '');
  if (parsed == null) return fallback;
  return parsed.clamp(min, max);
}

bool queryBool(Map<String, String> query, String key,
    {bool fallback = false}) {
  final value = query[key];
  if (value == '1' || value == 'true') return true;
  if (value == '0' || value == 'false') return false;
  return fallback;
}

/// Updates the browser URL in place (web) without navigating, so
/// changing a tab/filter does not rebuild the screen or lose
/// scroll state. No-op effect off-web; failures are ignored —
/// URL state is a convenience, never load-bearing.
void replaceShareableUrl(String pathWithQuery) {
  try {
    SystemNavigator.routeInformationUpdated(
      location: pathWithQuery,
      replace: true,
    );
  } catch (_) {
    // Non-web / test environments: nothing to update.
  }
}
