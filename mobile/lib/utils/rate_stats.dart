import 'dart:math' as math;

/// The one confidence-interval (CI) method used for every rate on
/// the published benchmark page and in the bundled published asset:
/// the exact two-sided Clopper–Pearson interval, matching the
/// `exact_95ci` values recorded in the source artifacts. Dashboard
/// cards read those asset values and the benchmark chart computes
/// the same interval from the same counts, so the two cannot drift
/// apart the way a Wilson chart interval and an exact asset
/// interval did (1/50: Wilson 0.4–10.5% vs exact 0.1–10.6%).
const String rateCiMethodLabel = 'Clopper–Pearson exact';

/// A 95% confidence interval for a binomial rate. [method] is part
/// of the label wherever the interval is shown, so an interval is
/// never presented without the method that produced it.
class RateInterval {
  final double low;
  final double high;
  final int denominator;
  final String method;

  const RateInterval({
    required this.low,
    required this.high,
    required this.denominator,
    this.method = rateCiMethodLabel,
  });

  String get label => '95% CI ${(low * 100).toStringAsFixed(1)}–'
      '${(high * 100).toStringAsFixed(1)}% ($method, n=$denominator)';
}

/// Exact two-sided 95% Clopper–Pearson interval for
/// [successes]/[denominator]: the beta-quantile interval
/// Beta(0.025; k, n-k+1) to Beta(0.975; k+1, n-k), with the
/// conventional 0 / 1 endpoints at k=0 / k=n. Null when the count
/// is impossible or the denominator is missing — no interval is
/// claimed for an unrecorded rate.
RateInterval? clopperPearsonIntervalForCount(int successes, int denominator) {
  if (denominator <= 0 || successes < 0 || successes > denominator) {
    return null;
  }
  final low = successes == 0
      ? 0.0
      : _betaQuantile(0.025, successes.toDouble(),
          (denominator - successes + 1).toDouble());
  final high = successes == denominator
      ? 1.0
      : _betaQuantile(0.975, (successes + 1).toDouble(),
          (denominator - successes).toDouble());
  return RateInterval(
    low: low.clamp(0.0, 1.0),
    high: high.clamp(0.0, 1.0),
    denominator: denominator,
  );
}

/// Clopper–Pearson interval from a reported [rate] and its
/// [denominator]; the numerator is recovered exactly as the count
/// labels recover it (rate × denominator, rounded).
RateInterval? clopperPearsonInterval(double? rate, int denominator) {
  if (rate == null || denominator <= 0) return null;
  return clopperPearsonIntervalForCount(
      (rate.clamp(0.0, 1.0) * denominator).round(), denominator);
}

/// Beta quantile by bisection on the regularized incomplete beta
/// function. 200 halvings of [0, 1] far exceed double precision;
/// the loop stops once the bracket is below 1e-12.
double _betaQuantile(double p, double a, double b) {
  var lo = 0.0;
  var hi = 1.0;
  for (var i = 0; i < 200 && hi - lo > 1e-12; i++) {
    final mid = (lo + hi) / 2;
    if (_regularizedIncompleteBeta(mid, a, b) < p) {
      lo = mid;
    } else {
      hi = mid;
    }
  }
  return (lo + hi) / 2;
}

/// Regularized incomplete beta I_x(a, b) via the continued-fraction
/// expansion (Numerical Recipes `betai`/`betacf`).
double _regularizedIncompleteBeta(double x, double a, double b) {
  if (x <= 0) return 0;
  if (x >= 1) return 1;
  final front = math.exp(_logGamma(a + b) -
      _logGamma(a) -
      _logGamma(b) +
      a * math.log(x) +
      b * math.log(1 - x));
  if (x < (a + 1) / (a + b + 2)) {
    return front * _betaContinuedFraction(x, a, b) / a;
  }
  return 1 - front * _betaContinuedFraction(1 - x, b, a) / b;
}

double _betaContinuedFraction(double x, double a, double b) {
  const maxIterations = 200;
  const epsilon = 3e-14;
  const tiny = 1e-300;
  final qab = a + b;
  final qap = a + 1;
  final qam = a - 1;
  var c = 1.0;
  var d = 1 - qab * x / qap;
  if (d.abs() < tiny) d = tiny;
  d = 1 / d;
  var h = d;
  for (var m = 1; m <= maxIterations; m++) {
    final m2 = 2 * m;
    var aa = m * (b - m) * x / ((qam + m2) * (a + m2));
    d = 1 + aa * d;
    if (d.abs() < tiny) d = tiny;
    c = 1 + aa / c;
    if (c.abs() < tiny) c = tiny;
    d = 1 / d;
    h *= d * c;
    aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2));
    d = 1 + aa * d;
    if (d.abs() < tiny) d = tiny;
    c = 1 + aa / c;
    if (c.abs() < tiny) c = tiny;
    d = 1 / d;
    final delta = d * c;
    h *= delta;
    if ((delta - 1).abs() < epsilon) break;
  }
  return h;
}

/// Lanczos approximation of ln Γ(x) for x > 0.
double _logGamma(double x) {
  const coefficients = [
    0.99999999999980993,
    676.5203681218851,
    -1259.1392167224028,
    771.32342877765313,
    -176.61502916214059,
    12.507343278686905,
    -0.13857109526572012,
    9.9843695780195716e-6,
    1.5056327351493116e-7,
  ];
  if (x < 0.5) {
    return math.log(math.pi) -
        math.log(math.sin(math.pi * x)) -
        _logGamma(1 - x);
  }
  final shifted = x - 1;
  var sum = coefficients[0];
  for (var i = 1; i < coefficients.length; i++) {
    sum += coefficients[i] / (shifted + i);
  }
  final t = shifted + 7.5;
  return 0.9189385332046727 + (shifted + 0.5) * math.log(t) - t + math.log(sum);
}

/// Legacy Wilson score interval, retained only for the
/// comparison / experiment-detail screens outside the published
/// benchmark page. Do not use it for published-benchmark rates:
/// those use [clopperPearsonInterval] everywhere so the page, the
/// chart and the bundled asset agree. Null when the rate or
/// denominator is missing.
RateInterval? wilsonInterval(double? rate, int denominator) {
  if (rate == null || denominator <= 0) return null;
  final p = rate.clamp(0.0, 1.0);
  const z = 1.96;
  final n = denominator.toDouble();
  final denom = 1 + z * z / n;
  final centre = (p + z * z / (2 * n)) / denom;
  final margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom;
  return RateInterval(
    low: (centre - margin).clamp(0.0, 1.0),
    high: (centre + margin).clamp(0.0, 1.0),
    denominator: denominator,
    method: 'Wilson',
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
    final label =
        (raw == null || raw.trim().isEmpty) ? 'Not reported' : raw.trim();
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
