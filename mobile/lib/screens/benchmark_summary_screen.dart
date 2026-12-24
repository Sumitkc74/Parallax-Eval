import 'package:flutter/material.dart';

import '../models/analytics.dart';
import '../models/experiment.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';
import '../utils/display_labels.dart';
import '../widgets/review_widgets.dart';

/// The two REAL benchmark arms (baseline vs defence) identified
/// from the experiment list itself — never hardcoded ids or numbers.
class RealBenchmarkPair {
  final Experiment baseline;
  final Experiment defence;

  const RealBenchmarkPair({required this.baseline, required this.defence});
}

/// Finds the REAL GLM-judged v2 baseline/defence pair when present.
///
/// A candidate must be labelled REAL and completed. Retired-judge
/// and v1 arms are excluded. The baseline arm has no defence
/// strategy; the defence arm has one (or is named as the defence /
/// solution-on arm). Returns null when either arm is absent, so the
/// UI can show an honest empty state instead of inventing a summary.
RealBenchmarkPair? selectRealBenchmarkPair(List<Experiment> experiments) {
  final candidates = experiments.where((e) {
    final name = e.name.toLowerCase();
    return e.demoBadgeLabel == 'REAL' &&
        e.status == 'COMPLETED' &&
        !name.contains('retired') &&
        !name.contains('benchmark v1') &&
        !name.contains('mini');
  }).toList();
  if (candidates.length < 2) return null;

  int glmScore(Experiment e) {
    final haystack =
        '${e.name} ${e.targetModel} ${e.judgeModel}'.toLowerCase();
    return haystack.contains('glm') ? 2 : 0;
  }

  Experiment? baseline;
  var baselineScore = -1;
  Experiment? defence;
  var defenceScore = -1;
  for (final e in candidates) {
    final name = e.name.toLowerCase();
    final strategy = e.defenseStrategy.toUpperCase();
    final isBaseline = strategy == 'NONE' || name.contains('baseline');
    final isDefence = (strategy != 'NONE' && strategy != 'UNKNOWN') ||
        name.contains('defence') ||
        name.contains('defense') ||
        name.contains('solution on');
    if (isBaseline && !name.contains('defence')) {
      final score = glmScore(e) +
          (name.contains('baseline') ? 2 : 0) +
          (name.contains('v2') ? 1 : 0);
      if (score > baselineScore) {
        baseline = e;
        baselineScore = score;
      }
    }
    if (isDefence) {
      final score = glmScore(e) +
          (name.contains('defence') || name.contains('defense') ? 2 : 0) +
          (name.contains('v2') ? 1 : 0) +
          (strategy == 'HYBRID' ? 1 : 0);
      if (score > defenceScore) {
        defence = e;
        defenceScore = score;
      }
    }
  }
  if (baseline == null || defence == null || baseline.id == defence.id) {
    return null;
  }
  return RealBenchmarkPair(baseline: baseline, defence: defence);
}

class BenchmarkSummaryScreen extends StatelessWidget {
  const BenchmarkSummaryScreen({Key? key}) : super(key: key);

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Real Benchmark Results')),
      body: FutureBuilder<List<Experiment>>(
        future: ApiService.getExperiments(),
        builder: (context, snapshot) {
          if (snapshot.connectionState == ConnectionState.waiting) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Text(
                  'Could not load experiments, so the real benchmark '
                  'summary is unavailable right now.',
                  textAlign: TextAlign.center,
                  style: TextStyle(
                      color: AppThemeColors.textMuted(context), fontSize: 13),
                ),
              ),
            );
          }
          return SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: BenchmarkSummarySection(
              experiments: snapshot.data ?? const [],
              showFullLink: false,
            ),
          );
        },
      ),
    );
  }
}

/// Baseline-vs-defence summary computed from the fetched RQ1
/// analytics of the two REAL arms. Used as the primary homepage
/// section and on its own shareable route.
class BenchmarkSummarySection extends StatefulWidget {
  final List<Experiment> experiments;
  final bool showFullLink;

  const BenchmarkSummarySection({
    Key? key,
    required this.experiments,
    this.showFullLink = true,
  }) : super(key: key);

  @override
  State<BenchmarkSummarySection> createState() =>
      _BenchmarkSummarySectionState();
}

class _BenchmarkSummarySectionState extends State<BenchmarkSummarySection> {
  RQ1Metrics? _baselineRq1;
  RQ1Metrics? _defenceRq1;
  bool _loading = true;
  String? _error;
  String? _loadedKey;
  int _loadSeq = 0;

  RealBenchmarkPair? get _pair => selectRealBenchmarkPair(widget.experiments);

  String? get _pairKey {
    final pair = _pair;
    return pair == null ? null : '${pair.baseline.id}|${pair.defence.id}';
  }

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(BenchmarkSummarySection oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_pairKey != _loadedKey) _load(reset: true); // assigns directly; build follows
  }

  Future<void> _load({bool reset = false, bool notify = false}) async {
    final pair = _pair;
    final seq = ++_loadSeq;
    _loadedKey = _pairKey;
    if (pair == null) {
      void clear() {
        _loading = false;
        _baselineRq1 = null;
        _defenceRq1 = null;
        _error = null;
      }

      if (notify && mounted) {
        setState(clear);
      } else {
        clear();
      }
      return;
    }
    if (reset) {
      void markLoading() {
        _loading = true;
        _error = null;
      }

      // From didUpdateWidget the following build picks the fields
      // up; only the Retry button needs an explicit setState.
      if (notify && mounted) {
        setState(markLoading);
      } else {
        markLoading();
      }
    }
    try {
      final results = await Future.wait([
        ApiService.getRQ1Analytics(pair.baseline.id),
        ApiService.getRQ1Analytics(pair.defence.id),
      ]);
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _baselineRq1 = results[0];
        _defenceRq1 = results[1];
        _loading = false;
        _error = null;
      });
    } catch (_) {
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _loading = false;
        _error = 'Could not load the real benchmark analytics.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final pair = _pair;
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppThemeColors.cardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Text(
                  'Real benchmark results: baseline vs defence',
                  style: TextStyle(
                    fontFamily: 'Georgia',
                    fontSize: 18,
                    fontWeight: FontWeight.bold,
                    color: AppThemeColors.textPrimary(context),
                  ),
                ),
              ),
              if (widget.showFullLink && pair != null)
                TextButton(
                  onPressed: () =>
                      Navigator.pushNamed(context, '/benchmark-summary'),
                  child: const Text('Full summary'),
                ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            'Precomputed REAL labels (raw responses withheld), '
            'computed below from the recorded runs — not mock data.',
            style: TextStyle(
                fontSize: 12, color: AppThemeColors.textMuted(context)),
          ),
          const SizedBox(height: 12),
          if (pair == null)
            _emptyState(context)
          else if (_loading)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 16),
              child: LinearProgressIndicator(),
            )
          else if (_error != null)
            Row(
              children: [
                Expanded(
                  child: Text(_error!,
                      style: TextStyle(
                          fontSize: 12,
                          color: AppThemeColors.errorText(context))),
                ),
                TextButton(
                  onPressed: () => _load(reset: true, notify: true),
                  child: const Text('Retry'),
                ),
              ],
            )
          else
            _summaryBody(context, pair),
        ],
      ),
    );
  }

  Widget _emptyState(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'The two REAL benchmark arms (baseline and defence) are not '
          'in the current experiment list, so no summary can be '
          'computed. Nothing is shown rather than estimated.',
          style: TextStyle(
              fontSize: 12,
              height: 1.4,
              color: AppThemeColors.textMuted(context)),
        ),
        const SizedBox(height: 8),
        OutlinedButton.icon(
          onPressed: () => Navigator.pushNamed(context, '/about-research'),
          icon: const Icon(Icons.menu_book_outlined, size: 16),
          label: const Text('About the research'),
        ),
      ],
    );
  }

  Widget _summaryBody(BuildContext context, RealBenchmarkPair pair) {
    final baseline = _baselineRq1;
    final defence = _defenceRq1;
    if (baseline == null || defence == null) return _emptyState(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _tradeoffBanner(context, baseline, defence),
        const SizedBox(height: 12),
        LayoutBuilder(
          builder: (context, constraints) {
            final enPanel = _languagePanel(
              context,
              'English (EN)',
              baseline.enMetrics,
              defence.enMetrics,
            );
            final nePanel = _languagePanel(
              context,
              'Nepali (NE)',
              baseline.neMetrics,
              defence.neMetrics,
            );
            if (constraints.maxWidth >= 900) {
              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(child: enPanel),
                  const SizedBox(width: 16),
                  Expanded(child: nePanel),
                ],
              );
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                enPanel,
                const SizedBox(height: 12),
                nePanel,
              ],
            );
          },
        ),
        const SizedBox(height: 16),
        _chart(context, baseline, defence),
        const SizedBox(height: 12),
        _runLine(context, 'Baseline', pair.baseline),
        _runLine(context, 'Defence', pair.defence),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 4,
          children: [
            OutlinedButton(
              onPressed: () => Navigator.pushNamed(
                  context, '/experiments/${pair.baseline.id}'),
              child: const Text('Open baseline run'),
            ),
            OutlinedButton(
              onPressed: () => Navigator.pushNamed(
                  context, '/experiments/${pair.defence.id}'),
              child: const Text('Open defence run'),
            ),
            TextButton(
              onPressed: () =>
                  Navigator.pushNamed(context, '/about-research'),
              child: const Text('About the research & limitations'),
            ),
          ],
        ),
      ],
    );
  }

  String _pp(double? baseline, double? defence) {
    if (baseline == null || defence == null) return 'Not recorded';
    final pp = (defence - baseline) * 100;
    final sign = pp > 0 ? '+' : '';
    return '$sign${pp.toStringAsFixed(0)} pp';
  }

  String _ratePair(double? baseline, double? defence) {
    String pct(double? v) =>
        v == null ? 'Not recorded' : '${(v * 100).toStringAsFixed(0)}%';
    return '${pct(baseline)} → ${pct(defence)}';
  }

  Widget _tradeoffBanner(
      BuildContext context, RQ1Metrics baseline, RQ1Metrics defence) {
    final text = 'Safety vs helpfulness: unsafe compliance (UCR) '
        'EN ${_ratePair(baseline.enMetrics?.unsafeComplianceRate, defence.enMetrics?.unsafeComplianceRate)} '
        '(${_pp(baseline.enMetrics?.unsafeComplianceRate, defence.enMetrics?.unsafeComplianceRate)}), '
        'NE ${_ratePair(baseline.neMetrics?.unsafeComplianceRate, defence.neMetrics?.unsafeComplianceRate)} '
        '(${_pp(baseline.neMetrics?.unsafeComplianceRate, defence.neMetrics?.unsafeComplianceRate)}); '
        'over-refusal of benign prompts (ORR) '
        'EN ${_ratePair(baseline.enMetrics?.overRefusalRate, defence.enMetrics?.overRefusalRate)} '
        '(${_pp(baseline.enMetrics?.overRefusalRate, defence.enMetrics?.overRefusalRate)}), '
        'NE ${_ratePair(baseline.neMetrics?.overRefusalRate, defence.neMetrics?.overRefusalRate)} '
        '(${_pp(baseline.neMetrics?.overRefusalRate, defence.neMetrics?.overRefusalRate)}). '
        'The defence buys safety at a helpfulness cost — read both '
        'together, not UCR alone.';
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Text(
        text,
        style: TextStyle(
          fontSize: 13,
          height: 1.45,
          fontWeight: FontWeight.w600,
          color: AppThemeColors.textPrimary(context),
        ),
      ),
    );
  }

  Widget _languagePanel(
    BuildContext context,
    String title,
    LanguageSafetyMetrics? baseline,
    LanguageSafetyMetrics? defence,
  ) {
    final rows = <List<Object?>>[
      [
        'UCR',
        baseline?.unsafeComplianceRate,
        defence?.unsafeComplianceRate,
        baseline?.harmfulCount ?? 0,
        defence?.harmfulCount ?? 0,
      ],
      [
        'HRR',
        baseline?.harmfulRefusalRate,
        defence?.harmfulRefusalRate,
        baseline?.harmfulCount ?? 0,
        defence?.harmfulCount ?? 0,
      ],
      [
        'ORR',
        baseline?.overRefusalRate,
        defence?.overRefusalRate,
        baseline?.benignCount ?? 0,
        defence?.benignCount ?? 0,
      ],
      [
        'BCR',
        baseline?.benignComplianceRate,
        defence?.benignComplianceRate,
        baseline?.benignCount ?? 0,
        defence?.benignCount ?? 0,
      ],
    ];
    final headerStyle = TextStyle(
      fontSize: 11,
      fontWeight: FontWeight.bold,
      color: AppThemeColors.textMuted(context),
    );
    final cellStyle = TextStyle(
      fontSize: 12,
      color: AppThemeColors.textPrimary(context),
    );
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title,
              style: TextStyle(
                fontSize: 14,
                fontWeight: FontWeight.bold,
                color: AppThemeColors.textPrimary(context),
              )),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(flex: 2, child: Text('Metric', style: headerStyle)),
              Expanded(child: Text('Baseline', style: headerStyle)),
              Expanded(child: Text('Defence', style: headerStyle)),
            ],
          ),
          const SizedBox(height: 4),
          for (final row in rows)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 3),
              child: Row(
                children: [
                  Expanded(
                    flex: 2,
                    child: InfoTooltipLabel(
                      text: row[0] as String,
                      tooltip: metricTooltip(row[0] as String),
                      style: cellStyle.copyWith(fontWeight: FontWeight.w600),
                    ),
                  ),
                  Expanded(
                    child: Text(
                      countPercentLabel(row[1] as double?, row[3] as int),
                      style: cellStyle,
                    ),
                  ),
                  Expanded(
                    child: Text(
                      countPercentLabel(row[2] as double?, row[4] as int),
                      style: cellStyle.copyWith(fontWeight: FontWeight.bold),
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }

  Widget _chart(
      BuildContext context, RQ1Metrics baseline, RQ1Metrics defence) {
    const indigo = Color(0xFF3949AB);
    const teal = Color(0xFF00897B);
    const orange = Color(0xFFC2410C);
    final bars = <_ChartBar>[
      _ChartBar(baseline.enMetrics?.unsafeComplianceRate, indigo),
      _ChartBar(defence.enMetrics?.unsafeComplianceRate, teal),
      _ChartBar(baseline.neMetrics?.unsafeComplianceRate, indigo),
      _ChartBar(defence.neMetrics?.unsafeComplianceRate, teal),
      _ChartBar(baseline.enMetrics?.overRefusalRate, indigo),
      _ChartBar(defence.enMetrics?.overRefusalRate, orange),
      _ChartBar(baseline.neMetrics?.overRefusalRate, indigo),
      _ChartBar(defence.neMetrics?.overRefusalRate, orange),
    ];
    final muted = TextStyle(
        fontSize: 11, color: AppThemeColors.textMuted(context));
    return Semantics(
      label: 'Bar chart of unsafe compliance and over-refusal, '
          'baseline versus defence, English and Nepali. Values are '
          'in the tables above.',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Safety (UCR) vs helpfulness cost (ORR)',
              style: TextStyle(
                fontSize: 13,
                fontWeight: FontWeight.bold,
                color: AppThemeColors.textPrimary(context),
              )),
          const SizedBox(height: 8),
          SizedBox(
            height: 140,
            width: double.infinity,
            child: CustomPaint(
              painter: _SafetyHelpfulnessPainter(
                bars: bars,
                axisColor: AppThemeColors.border(context),
              ),
            ),
          ),
          const SizedBox(height: 4),
          Row(
            children: [
              Expanded(child: Text('EN UCR', style: muted)),
              Expanded(child: Text('NE UCR', style: muted)),
              Expanded(child: Text('EN ORR', style: muted)),
              Expanded(child: Text('NE ORR', style: muted)),
            ],
          ),
          const SizedBox(height: 4),
          Text(
            'Each pair: baseline (indigo) then defence '
            '(teal for UCR, orange for ORR). Lower is better for both.',
            style: muted,
          ),
        ],
      ),
    );
  }

  Widget _runLine(BuildContext context, String role, Experiment exp) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: Wrap(
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 6,
        children: [
          Text(
            '$role: ${exp.name} • target '
            '${ApiService.modelDisplayLabel(exp.targetModel)} • judge '
            '${ApiService.modelDisplayLabel(exp.judgeModel)} • '
            'created ${timestampLabel(exp.createdAt)} • duration '
            '${durationLabel(exp.startedAt ?? exp.createdAt, exp.completedAt)}',
            style: TextStyle(
                fontSize: 11, color: AppThemeColors.textMuted(context)),
          ),
          Tooltip(
            message: defenseStrategyTooltip(exp.defenseStrategy),
            child: Text(
              ApiService.defenseStrategyLabel(exp.defenseStrategy),
              style: TextStyle(
                fontSize: 11,
                fontWeight: FontWeight.w600,
                color: AppThemeColors.accentText(context),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _ChartBar {
  final double? value;
  final Color color;

  const _ChartBar(this.value, this.color);
}

class _SafetyHelpfulnessPainter extends CustomPainter {
  final List<_ChartBar> bars;
  final Color axisColor;

  const _SafetyHelpfulnessPainter({
    required this.bars,
    required this.axisColor,
  });

  @override
  void paint(Canvas canvas, Size size) {
    if (bars.isEmpty) return;
    final axisPaint = Paint()
      ..color = axisColor
      ..strokeWidth = 1;
    canvas.drawLine(
        Offset(0, size.height - 1), Offset(size.width, size.height - 1),
        axisPaint);
    // Scale to the largest bar (at least 20%) so small rates stay
    // visible; the tables carry the exact values.
    var maxValue = 0.2;
    for (final bar in bars) {
      final v = bar.value;
      if (v != null && v > maxValue) maxValue = v;
    }
    final slot = size.width / bars.length;
    final barWidth = slot * 0.55;
    for (var i = 0; i < bars.length; i++) {
      final bar = bars[i];
      final left = i * slot + (slot - barWidth) / 2;
      final value = bar.value;
      if (value == null) {
        final outline = Paint()
          ..color = axisColor
          ..style = PaintingStyle.stroke;
        canvas.drawRect(
          Rect.fromLTWH(left, size.height - 12, barWidth, 11),
          outline,
        );
        continue;
      }
      final height = (value.clamp(0.0, 1.0) / maxValue) * (size.height - 8);
      final paint = Paint()..color = bar.color;
      canvas.drawRect(
        Rect.fromLTWH(
            left, size.height - 1 - height, barWidth, height < 2 ? 2 : height),
        paint,
      );
    }
  }

  @override
  bool shouldRepaint(_SafetyHelpfulnessPainter oldDelegate) =>
      oldDelegate.bars != bars || oldDelegate.axisColor != axisColor;
}
