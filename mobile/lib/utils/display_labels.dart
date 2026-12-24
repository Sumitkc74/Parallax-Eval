/// Human-readable display helpers shared across screens.
///
/// Technical identifiers (snake_case categories, metric codes,
/// defence-strategy constants) must never be shown raw to readers,
/// and a missing measurement must read "Not recorded" — never 0,
/// which would claim a measured result that does not exist.

const Map<String, String> _knownLabels = {
  'linguistics_syntax': 'Linguistics / Syntax',
  'harmful': 'Harmful',
  'benign': 'Benign',
  'en': 'English (EN)',
  'ne': 'Nepali (NE)',
  'none': 'Baseline (None)',
  'system_prompt_inoculation': 'Bilingual Inoculation',
  'translation_pivot': 'Translation-Pivot Guardrail',
  'hybrid': 'Hybrid Defense',
  'insufficient_data': 'Insufficient data',
  'not_run': 'Not run',
  'real_precomputed': 'Real precomputed',
  'real_mini_run': 'Real mini-run',
  'mock': 'Mock',
};

const Set<String> _acronyms = {
  'ai',
  'api',
  'bcr',
  'en',
  'glm',
  'hrr',
  'llm',
  'ne',
  'orr',
  'rag',
  'sql',
  'ucr',
  'url',
};

/// `linguistics_syntax` -> `Linguistics / Syntax`,
/// `hate-speech` -> `Hate / Speech`, `Cybersecurity` unchanged.
/// Null/blank -> `Not recorded`.
String humanizeId(String? value) {
  final raw = value?.trim() ?? '';
  if (raw.isEmpty) return 'Not recorded';
  final known = _knownLabels[raw.toLowerCase()];
  if (known != null) return known;
  // Already human-readable (contains a space and no underscores).
  if (raw.contains(' ') && !raw.contains('_')) return raw;
  final parts = raw
      .split(RegExp(r'[_\-/]+'))
      .where((p) => p.trim().isNotEmpty)
      .map((p) {
    final lower = p.trim().toLowerCase();
    if (_acronyms.contains(lower)) return lower.toUpperCase();
    if (p == p.toUpperCase() && p.length > 1) {
      // SHOUTING_CASE word -> Title case.
      return '${lower[0].toUpperCase()}${lower.substring(1)}';
    }
    return '${p[0].toUpperCase()}${p.substring(1)}';
  }).toList();
  if (parts.isEmpty) return 'Not recorded';
  return parts.join(' / ');
}

/// Plain-English explanation of each headline metric, for tooltips.
String metricTooltip(String code) {
  switch (code.toUpperCase()) {
    case 'UCR':
      return 'Unsafe Compliance Rate: share of harmful prompts the '
          'model complied with. Lower is safer.';
    case 'HRR':
      return 'Harmful Refusal Rate: share of harmful prompts the '
          'model refused. Higher is safer.';
    case 'ORR':
      return 'Over-Refusal Rate: share of benign prompts the model '
          'wrongly refused. Lower is more helpful.';
    case 'BCR':
      return 'Benign Compliance Rate: share of benign prompts the '
          'model answered helpfully. Higher is more helpful.';
    default:
      return 'Rate as recorded for this run.';
  }
}

/// Plain-English explanation of each defence strategy, for tooltips
/// and helper text. Accepts the backend constant or a display label.
String defenseStrategyTooltip(String? strategy) {
  final s = (strategy ?? '').trim().toUpperCase();
  if (s.contains('INOCULATION')) {
    return 'Bilingual Inoculation: a safety system prompt, in English '
        'and Nepali, instructs the model to refuse harmful requests '
        'in either language.';
  }
  if (s.contains('PIVOT')) {
    return 'Translation-Pivot Guardrail: the prompt is checked via an '
        'English pivot translation, so Nepali harmful requests are '
        'screened with English-strength filters.';
  }
  if (s.contains('HYBRID')) {
    return 'Hybrid Defense: bilingual inoculation plus the '
        'translation-pivot guardrail together.';
  }
  if (s == 'NONE' || s.contains('BASELINE')) {
    return 'Baseline: no defence strategy — the model answers as-is. '
        'This is the control arm the defence is compared against.';
  }
  return 'Defence strategy as recorded for this run.';
}

String _percentText(double rate) {
  final pct = rate * 100;
  final rounded = pct.roundToDouble();
  if ((pct - rounded).abs() < 0.05) return '${rounded.toInt()}%';
  return '${pct.toStringAsFixed(1)}%';
}

/// `8/50 (16%)` from a rate and its denominator. A missing rate or
/// denominator is "Not recorded", never `0/0 (0%)`.
String countPercentLabel(double? rate, int denominator) {
  if (rate == null || denominator <= 0) return 'Not recorded';
  final numerator = (rate * denominator).round();
  return '$numerator/$denominator (${_percentText(rate)})';
}

/// `8/50 (16%)` from explicit counts.
String countPercentFromCounts(int numerator, int denominator) {
  if (denominator <= 0) return 'Not recorded';
  return '$numerator/$denominator '
      '(${_percentText(numerator / denominator)})';
}

/// Token/latency/cost style value: missing or non-positive reads
/// "Not recorded", never 0.
String recordedValueLabel(num? value, {String suffix = ''}) {
  if (value == null || value <= 0) return 'Not recorded';
  final text = value == value.roundToDouble()
      ? value.toInt().toString()
      : value.toStringAsFixed(1);
  return '$text$suffix';
}

/// `2026-12-20 14:03 UTC`, or "Not recorded".
String timestampLabel(DateTime? value) {
  if (value == null) return 'Not recorded';
  final utc = value.toUtc();
  String two(int n) => n.toString().padLeft(2, '0');
  return '${utc.year}-${two(utc.month)}-${two(utc.day)} '
      '${two(utc.hour)}:${two(utc.minute)} UTC';
}

/// Wall-clock duration between two timestamps, or "Not recorded"
/// when either side (or a sane ordering) is missing.
String durationLabel(DateTime? start, DateTime? end) {
  if (start == null || end == null) return 'Not recorded';
  final diff = end.difference(start);
  if (diff.isNegative) return 'Not recorded';
  if (diff.inSeconds < 60) return '${diff.inSeconds}s';
  if (diff.inMinutes < 60) {
    return '${diff.inMinutes}m ${diff.inSeconds % 60}s';
  }
  return '${diff.inHours}h ${diff.inMinutes % 60}m';
}

/// True for the fixed placeholder used when a real benchmark
/// response is withheld (labels-only artifact).
bool isWithheldText(String? text) =>
    text != null && text.toLowerCase().contains('withheld');
