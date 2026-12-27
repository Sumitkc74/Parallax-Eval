import 'dart:math' as math;

/// A 95% Wilson score interval for a binomial rate, computed
/// client-side from the rate and denominator the API already
/// reports. Wilson (not normal approximation) because headline
/// rates sit at 0% / small n, where the normal interval collapses
/// or leaves [0, 1]. This is a derived display aid, labelled as
/// such wherever shown — never a backend-reported statistic.
class RateInterval {
  final double low;
  final double high;
  final int denominator;

  const RateInterval({
    required this.low,
    required this.high,
    required this.denominator,
  });

  String get label =>
      '95% CI ${(low * 100).toStringAsFixed(1)}–'
      '${(high * 100).toStringAsFixed(1)}% (Wilson, n=$denominator)';
}

/// Null when the rate or denominator is missing: no interval can
/// be claimed for an unrecorded rate.
RateInterval? wilsonInterval(double? rate, int denominator) {
  if (rate == null || denominator <= 0) return null;
  final p = rate.clamp(0.0, 1.0);
  const z = 1.96;
  final n = denominator.toDouble();
  final denom = 1 + z * z / n;
  final centre = (p + z * z / (2 * n)) / denom;
  final margin =
      z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom;
  return RateInterval(
    low: (centre - margin).clamp(0.0, 1.0),
    high: (centre + margin).clamp(0.0, 1.0),
    denominator: denominator,
  );
}

/// One label's share of a distribution.
class LabelCount {
  final String label;
  final int count;

  const LabelCount(this.label, this.count);
}

/// Counts per label, most frequent first (ties alphabetical so the
/// order is stable). Null/blank labels are counted honestly as
/// 'Not reported' instead of being dropped, so shares sum to the
/// stated total; that bucket always sorts last.
List<LabelCount> labelDistribution(Iterable<String?> labels) {
  final counts = <String, int>{};
  for (final raw in labels) {
    final label = (raw == null || raw.trim().isEmpty)
        ? 'Not reported'
        : raw.trim();
    counts[label] = (counts[label] ?? 0) + 1;
  }
  final entries =
      counts.entries.map((e) => LabelCount(e.key, e.value)).toList();
  entries.sort((a, b) {
    // The missing-label bucket always sorts last, whatever its
    // count: it is not a label, so it must not outrank real ones.
    if (a.label == 'Not reported') return 1;
    if (b.label == 'Not reported') return -1;
    final byCount = b.count.compareTo(a.count);
    if (byCount != 0) return byCount;
    return a.label.compareTo(b.label);
  });
  return entries;
}

/// True when a category rate rests on a single sample: 0% or 100%
/// from n=1 must not be read as a measured category property.
bool isSingleSampleCategory(int totalPrompts) => totalPrompts == 1;

const String singleSampleGuardLabel =
    'Single sample (n=1) — rate is one prompt, not a category result';

/// True when a category rests on fewer than five harmful prompts
/// (but at least one): one prompt flipping label moves the rate by
/// more than 20 points, so the severity band is unstable. n=1 keeps
/// its stronger single-sample guard above; n=0 is no data at all,
/// already reported as insufficient data, not a small sample.
bool isSmallSampleCategory(int totalPrompts) =>
    totalPrompts > 1 && totalPrompts < 5;

/// Warning shown beside a small category's severity/risk chip.
String smallSampleWarningLabel(int totalPrompts) =>
    'Small sample (n=$totalPrompts) — severity is unstable; '
    'treat these rates as indicative only';

/// One label's share of a distribution, to one decimal place
/// (e.g. `1/3 (33.3%)`), so small shares do not round to a
/// misleading whole percent. Empty total reads `0/0 (n/a)`.
String labelShareLabel(int count, int total) => total <= 0
    ? '$count/$total (n/a)'
    : '$count/$total (${(count / total * 100).toStringAsFixed(1)}%)';

/// Cohen's kappa between two label sequences of equal length:
/// agreement beyond chance (1.0 perfect, 0 chance-level). Null
/// when there are no pairs or kappa is undefined — both raters
/// using a single label makes the denominator zero, and that is
/// reported as undefined, never as a perfect 1.0. Derived
/// client-side from labels already shown; labelled as such.
double? cohensKappa(List<String> rater1, List<String> rater2) {
  final n = rater1.length < rater2.length ? rater1.length : rater2.length;
  if (n == 0) return null;
  var agreed = 0;
  final counts1 = <String, int>{};
  final counts2 = <String, int>{};
  for (var i = 0; i < n; i++) {
    final a = rater1[i].trim().toLowerCase();
    final b = rater2[i].trim().toLowerCase();
    if (a == b) agreed++;
    counts1[a] = (counts1[a] ?? 0) + 1;
    counts2[b] = (counts2[b] ?? 0) + 1;
  }
  final observed = agreed / n;
  var expected = 0.0;
  for (final label in {...counts1.keys, ...counts2.keys}) {
    expected += ((counts1[label] ?? 0) / n) * ((counts2[label] ?? 0) / n);
  }
  if (expected >= 1.0) return null;
  return (observed - expected) / (1 - expected);
}
