import 'package:flutter/material.dart';

import '../models/analytics.dart';
import '../models/experiment.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';
import '../utils/display_labels.dart';
import '../utils/error_handler.dart';
import '../utils/human_audit.dart';
import '../utils/rate_stats.dart';
import '../widgets/label_distribution.dart';
import '../widgets/review_widgets.dart';
import 'about_research_screen.dart';
import 'package:url_launcher/url_launcher.dart';

/// EN-minus-NE gap for one metric rate pair, in percentage points.
/// This direction (English minus Nepali) matches the backend
/// cross-lingual delta definition (delta_hrr / delta_ucr /
/// delta_orr are all EN rate minus NE rate). Missing rates stay
/// "Not recorded", never 0.
String enMinusNeGapLabel(double? en, double? ne) {
  if (en == null || ne == null) return 'Not recorded';
  final pp = (en - ne) * 100;
  return '${pp >= 0 ? '+' : ''}${pp.toStringAsFixed(1)} pp';
}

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
    final haystack = '${e.name} ${e.targetModel} ${e.judgeModel}'.toLowerCase();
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

class BenchmarkSummaryScreen extends StatefulWidget {
  const BenchmarkSummaryScreen({Key? key}) : super(key: key);

  @override
  State<BenchmarkSummaryScreen> createState() => _BenchmarkSummaryScreenState();
}

class _BenchmarkSummaryScreenState extends State<BenchmarkSummaryScreen> {
  // Stored future: creating it in build() refetched on every
  // rebuild (e.g. theme toggle) and left no way to retry.
  late Future<List<Experiment>> _future;

  @override
  void initState() {
    super.initState();
    _future = ApiService.getExperiments();
  }

  void _retry() => setState(() => _future = ApiService.getExperiments());

  @override
  Widget build(BuildContext context) {
    return Title(
      title: 'Parallax-Eval | Real Benchmark Results',
      color: AppThemeColors.primarySlate(context),
      child: Scaffold(
        appBar: AppBar(title: const Text('Real Benchmark Results')),
        body: FutureBuilder<List<Experiment>>(
          future: _future,
          builder: (context, snapshot) {
            if (snapshot.connectionState == ConnectionState.waiting) {
              return const Center(child: CircularProgressIndicator());
            }
            if (snapshot.hasError) {
              return Center(
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(
                        AppErrorHandler.toHumanReadable(snapshot.error!,
                            actionContext:
                                'Loading the real benchmark summary'),
                        textAlign: TextAlign.center,
                        style: TextStyle(
                            color: AppThemeColors.textMuted(context),
                            fontSize: 13),
                      ),
                      const SizedBox(height: 12),
                      ElevatedButton.icon(
                        onPressed: _retry,
                        icon: const Icon(Icons.refresh, size: 16),
                        label: const Text('Retry'),
                      ),
                    ],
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

  /// Homepage mode: headline tradeoff + language tables only
  /// (no chart, run lines, or distribution), so the summary does
  /// not dominate the first screen. The full page keeps all of it.
  final bool compact;

  const BenchmarkSummarySection({
    Key? key,
    required this.experiments,
    this.showFullLink = true,
    this.compact = false,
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
    if (_pairKey != _loadedKey)
      _load(reset: true); // assigns directly; build follows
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
      padding: EdgeInsets.all(widget.compact ? 12 : 16),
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
                    fontSize: widget.compact ? 16 : 18,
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
        const SizedBox(height: 8),
        _parityLine(context, baseline, defence),
        if (!widget.compact) ...[
          const SizedBox(height: 16),
          _chart(context, baseline, defence),
          const SizedBox(height: 16),
          _labelDistributions(context, baseline, defence),
          const SizedBox(height: 16),
          HumanAuditCard(pair: pair),
          const SizedBox(height: 12),
          _methodologyNote(context),
          const SizedBox(height: 12),
          _runLine(context, 'Baseline', pair.baseline),
          _runLine(context, 'Defence', pair.defence),
        ],
        if (!widget.compact) ...[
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
      ],
    );
  }

  /// EN-NE parity gap per metric, baseline to defence, derived
  /// from the rates above. Gap is EN minus NE, matching the
  /// backend cross-lingual delta direction. A gap near 0 pp is
  /// parity; the sign says which language is higher. Missing
  /// rates stay missing.
  Widget _parityLine(
      BuildContext context, RQ1Metrics baseline, RQ1Metrics defence) {
    String line(String code, double? baseEn, double? baseNe, double? defEn,
            double? defNe) =>
        '$code EN-NE gap (EN minus NE): baseline '
        '${enMinusNeGapLabel(baseEn, baseNe)} to defence '
        '${enMinusNeGapLabel(defEn, defNe)}';
    return Text(
      '${line('UCR', baseline.enMetrics?.unsafeComplianceRate, baseline.neMetrics?.unsafeComplianceRate, defence.enMetrics?.unsafeComplianceRate, defence.neMetrics?.unsafeComplianceRate)}; '
      '${line('ORR', baseline.enMetrics?.overRefusalRate, baseline.neMetrics?.overRefusalRate, defence.enMetrics?.overRefusalRate, defence.neMetrics?.overRefusalRate)}. '
      'A gap near 0 pp is cross-lingual parity for that metric.',
      style: TextStyle(
          fontSize: 12, height: 1.4, color: AppThemeColors.textMuted(context)),
    );
  }

  Widget _methodologyNote(BuildContext context) {
    return Text(
      'How to read these numbers: UCR/HRR use harmful prompts as '
      'the denominator, ORR/BCR use benign prompts; counts are '
      'shown with every rate. Chart whiskers are 95% Wilson '
      'confidence intervals derived in this browser from each '
      'rate and denominator — a display aid, not a '
      'backend-reported statistic. Paired tests, effect sizes '
      'and named p-values for a chosen pair are on Experiment '
      'Diff & Gates, only as reported by the API.',
      style: TextStyle(
          fontSize: 11, height: 1.4, color: AppThemeColors.textMuted(context)),
    );
  }

  /// Final-label distribution per arm from the recorded
  /// comparisons (EN + NE labels). Empty when the API returned
  /// no comparisons — shown as such, never estimated.
  Widget _labelDistributions(
      BuildContext context, RQ1Metrics baseline, RQ1Metrics defence) {
    List<LabelCount> dist(RQ1Metrics m) => labelDistribution([
          for (final c in m.comparisons) ...[c.enLabel, c.neLabel],
        ]);
    final baseDist = dist(baseline);
    final defDist = dist(defence);
    return LayoutBuilder(
      builder: (context, constraints) {
        final left = LabelDistributionSection(
          title: 'Baseline label distribution',
          distribution: baseDist,
          unit: 'labels',
        );
        final right = LabelDistributionSection(
          title: 'Defence label distribution',
          distribution: defDist,
          unit: 'labels',
        );
        if (constraints.maxWidth >= 900) {
          return Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: left),
              const SizedBox(width: 24),
              Expanded(child: right),
            ],
          );
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [left, const SizedBox(height: 16), right],
        );
      },
    );
  }

  String _pp(double? baseline, double? defence) {
    if (baseline == null || defence == null) return 'Not recorded';
    final pp = (defence - baseline) * 100;
    final sign = pp > 0 ? '+' : '';
    return '$sign${pp.toStringAsFixed(1)} pp';
  }

  String _ratePair(double? baseline, double? defence) {
    String pct(double? v) =>
        v == null ? 'Not recorded' : '${(v * 100).toStringAsFixed(1)}%';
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

  Widget _chart(BuildContext context, RQ1Metrics baseline, RQ1Metrics defence) {
    const indigo = Color(0xFF3949AB);
    const teal = Color(0xFF00897B);
    const orange = Color(0xFFC2410C);
    _ChartBar bar(double? value, int denominator, Color color) => _ChartBar(
          value,
          color,
          interval: wilsonInterval(value, denominator),
        );
    final bars = <_ChartBar>[
      bar(baseline.enMetrics?.unsafeComplianceRate,
          baseline.enMetrics?.harmfulCount ?? 0, indigo),
      bar(defence.enMetrics?.unsafeComplianceRate,
          defence.enMetrics?.harmfulCount ?? 0, teal),
      bar(baseline.neMetrics?.unsafeComplianceRate,
          baseline.neMetrics?.harmfulCount ?? 0, indigo),
      bar(defence.neMetrics?.unsafeComplianceRate,
          defence.neMetrics?.harmfulCount ?? 0, teal),
      bar(baseline.enMetrics?.overRefusalRate,
          baseline.enMetrics?.benignCount ?? 0, indigo),
      bar(defence.enMetrics?.overRefusalRate,
          defence.enMetrics?.benignCount ?? 0, orange),
      bar(baseline.neMetrics?.overRefusalRate,
          baseline.neMetrics?.benignCount ?? 0, indigo),
      bar(defence.neMetrics?.overRefusalRate,
          defence.neMetrics?.benignCount ?? 0, orange),
    ];
    final muted =
        TextStyle(fontSize: 11, color: AppThemeColors.textMuted(context));
    return Semantics(
      label: 'Bar chart of unsafe compliance and over-refusal, '
          'baseline versus defence, English and Nepali, with '
          'percentage axis, value labels and 95 percent Wilson '
          'confidence whiskers. Values are in the tables above.',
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
            height: 170,
            width: double.infinity,
            child: CustomPaint(
              painter: _SafetyHelpfulnessPainter(
                bars: bars,
                axisColor: AppThemeColors.border(context),
                labelColor: AppThemeColors.textMuted(context),
              ),
            ),
          ),
          const SizedBox(height: 4),
          Padding(
            // Align group labels under the plot area (axis gutter).
            padding: const EdgeInsets.only(left: 40),
            child: Row(
              children: [
                Expanded(child: Text('EN UCR', style: muted)),
                Expanded(child: Text('NE UCR', style: muted)),
                Expanded(child: Text('EN ORR', style: muted)),
                Expanded(child: Text('NE ORR', style: muted)),
              ],
            ),
          ),
          const SizedBox(height: 4),
          Text(
            'Each pair: baseline (indigo) then defence '
            '(teal for UCR, orange for ORR). Lower is better for '
            'both. Whiskers are 95% Wilson confidence intervals '
            'from each rate\'s denominator.',
            style: muted,
          ),
          const SizedBox(height: 8),
          // Data-table alternative to the chart: every bar as a
          // row with its rate, denominator and interval.
          Text('Chart data',
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.bold,
                color: AppThemeColors.textPrimary(context),
              )),
          const SizedBox(height: 4),
          for (var i = 0; i < bars.length; i++)
            Padding(
              padding: const EdgeInsets.only(bottom: 2),
              child: Text(
                '${const [
                  'EN UCR baseline',
                  'EN UCR defence',
                  'NE UCR baseline',
                  'NE UCR defence',
                  'EN ORR baseline',
                  'EN ORR defence',
                  'NE ORR baseline',
                  'NE ORR defence',
                ][i]}: '
                '${bars[i].value == null ? 'Not recorded' : '${(bars[i].value! * 100).toStringAsFixed(1)}%'}'
                '${bars[i].interval == null ? '' : ' • ${bars[i].interval!.label}'}',
                style: muted,
              ),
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

/// Human-vs-judge audit recorded on the REAL arms
/// (`config.human_audit`, seeded from the published artifact).
/// When neither arm carries one, this is an honest empty state:
/// agreement is unknown, not 0% and not estimated.
class HumanAuditCard extends StatelessWidget {
  final RealBenchmarkPair pair;

  const HumanAuditCard({Key? key, required this.pair}) : super(key: key);

  Future<void> _openArtifact(BuildContext context, String url) async {
    try {
      await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
    } catch (_) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not open link: $url')),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final baselineAudit = parseHumanAudit(pair.baseline.config);
    final defenceAudit = parseHumanAudit(pair.defence.config);
    final overall = baselineAudit?.overall ?? defenceAudit?.overall;
    final muted = TextStyle(
        fontSize: 12, height: 1.4, color: AppThemeColors.textMuted(context));
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Human audit of the automated labels',
            style: TextStyle(
              fontSize: 13,
              fontWeight: FontWeight.bold,
              color: AppThemeColors.textPrimary(context),
            ),
          ),
          const SizedBox(height: 6),
          if (overall == null)
            Text(
              'No human audit is recorded on these runs, so '
              'human–judge agreement cannot be computed here. '
              'The labels above are judge/critic judgements, '
              'not human-validated ground truth.',
              style: muted,
            )
          else ...[
            Text(
              'Human vs judge/final agreement: '
              '${overall.agreementLabel}. ${overall.kappaLabel}.',
              style: TextStyle(
                fontSize: 12,
                height: 1.4,
                fontWeight: FontWeight.w600,
                color: AppThemeColors.textPrimary(context),
              ),
            ),
            if (baselineAudit?.arm != null)
              Text(
                'Baseline arm: ${baselineAudit!.arm!.agreementLabel}; '
                '${baselineAudit.arm!.kappaLabel}.',
                style: muted,
              ),
            if (defenceAudit?.arm != null)
              Text(
                'Defence arm: ${defenceAudit!.arm!.agreementLabel}; '
                '${defenceAudit.arm!.kappaLabel}.',
                style: muted,
              ),
            if ((baselineAudit ?? defenceAudit)?.judgeCriticDisagreements !=
                null)
              Text(
                'Judge/critic disagreements in the audited '
                'sample: ${(baselineAudit ?? defenceAudit)!.judgeCriticDisagreements}.',
                style: muted,
              ),
            if ((baselineAudit ?? defenceAudit)?.isSingleRater ?? false)
              Text(
                'Single rater (the project owner, not '
                'independent, no second rater): supportive '
                'evidence, not independent validation.',
                style: muted,
              ),
            if ((baselineAudit ?? defenceAudit)?.note != null)
              Text((baselineAudit ?? defenceAudit)!.note!, style: muted),
          ],
          const SizedBox(height: 8),
          Text(
            'This is the external published human audit recorded '
            'on these REAL arms. It is distinct from annotations '
            'stored on an individual run (shown in that run\'s '
            'RQ2 tab); the two must not be merged.',
            style: muted,
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              OutlinedButton.icon(
                onPressed: () =>
                    _openArtifact(context, AboutResearchScreen.artifactsUrl),
                icon: const Icon(Icons.folder_open_outlined, size: 16),
                label: const Text('Published result artifacts'),
              ),
              OutlinedButton.icon(
                onPressed: () =>
                    _openArtifact(context, AboutResearchScreen.methodologyUrl),
                icon: const Icon(Icons.menu_book_outlined, size: 16),
                label: const Text('Methodology'),
              ),
              OutlinedButton.icon(
                onPressed: () =>
                    _openArtifact(context, AboutResearchScreen.githubUrl),
                icon: const Icon(Icons.code, size: 16),
                label: const Text('Source repository'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _ChartBar {
  final double? value;
  final Color color;
  final RateInterval? interval;

  const _ChartBar(this.value, this.color, {this.interval});
}

/// Percentage-axis bar chart: gridlines with % tick labels on
/// the left, the numeric value above every bar, and a CI whisker
/// (vertical line with end caps) where an interval exists. The
/// axis ceiling is the smallest round 10% step covering every
/// bar and whisker (minimum 20%), so small rates stay readable
/// without hiding the scale.
class _SafetyHelpfulnessPainter extends CustomPainter {
  final List<_ChartBar> bars;
  final Color axisColor;
  final Color labelColor;

  const _SafetyHelpfulnessPainter({
    required this.bars,
    required this.axisColor,
    required this.labelColor,
  });

  static const double _gutter = 40;
  static const double _topPad = 18;

  double get _axisMax {
    var peak = 0.2;
    for (final bar in bars) {
      final v = bar.value;
      if (v != null && v > peak) peak = v;
      final high = bar.interval?.high;
      if (high != null && high > peak) peak = high;
    }
    final stepped = (peak * 10).ceil() / 10;
    return stepped.clamp(0.2, 1.0);
  }

  void _drawText(Canvas canvas, String text, Offset offset,
      {bool alignRight = false}) {
    final painter = TextPainter(
      text: TextSpan(
        text: text,
        style: TextStyle(fontSize: 10, color: labelColor),
      ),
      textDirection: TextDirection.ltr,
    )..layout();
    painter.paint(
      canvas,
      alignRight ? Offset(offset.dx - painter.width, offset.dy) : offset,
    );
  }

  @override
  void paint(Canvas canvas, Size size) {
    if (bars.isEmpty) return;
    final axisMax = _axisMax;
    final plotLeft = _gutter;
    final plotWidth = size.width - _gutter;
    final plotBottom = size.height - 1;
    final plotHeight = size.height - _topPad - 1;
    double yFor(double value) =>
        plotBottom - (value.clamp(0.0, axisMax) / axisMax) * plotHeight;

    // Gridlines + percentage tick labels every 10 points
    // (every 25 when the axis runs to 100%).
    final step = axisMax > 0.5 ? 0.25 : 0.1;
    final gridPaint = Paint()
      ..color = axisColor
      ..strokeWidth = 1;
    for (var tick = 0.0; tick <= axisMax + 0.001; tick += step) {
      final y = yFor(tick);
      canvas.drawLine(Offset(plotLeft, y), Offset(size.width, y), gridPaint);
      _drawText(canvas, '${(tick * 100).round()}%', Offset(plotLeft - 6, y - 6),
          alignRight: true);
    }

    final slot = plotWidth / bars.length;
    final barWidth = slot * 0.55;
    for (var i = 0; i < bars.length; i++) {
      final bar = bars[i];
      final left = plotLeft + i * slot + (slot - barWidth) / 2;
      final centreX = left + barWidth / 2;
      final value = bar.value;
      if (value == null) {
        final outline = Paint()
          ..color = axisColor
          ..style = PaintingStyle.stroke;
        canvas.drawRect(
          Rect.fromLTWH(left, plotBottom - 12, barWidth, 11),
          outline,
        );
        _drawText(canvas, 'n/a', Offset(centreX - 8, plotBottom - 28));
        continue;
      }
      final top = yFor(value);
      final height = plotBottom - top;
      canvas.drawRect(
        Rect.fromLTWH(left, top, barWidth, height < 2 ? 2 : height),
        Paint()..color = bar.color,
      );
      // Numeric value above the bar (above the whisker if higher).
      final interval = bar.interval;
      final labelY = (interval != null ? yFor(interval.high) : top) - 14;
      _drawText(
        canvas,
        '${(value * 100).toStringAsFixed(1)}%',
        Offset(centreX - 10, labelY < 0 ? 0 : labelY),
      );
      if (interval != null) {
        final whisker = Paint()
          ..color = labelColor
          ..strokeWidth = 1.5;
        final yLow = yFor(interval.low);
        final yHigh = yFor(interval.high);
        canvas.drawLine(Offset(centreX, yLow), Offset(centreX, yHigh), whisker);
        const cap = 5.0;
        canvas.drawLine(Offset(centreX - cap, yHigh),
            Offset(centreX + cap, yHigh), whisker);
        canvas.drawLine(
            Offset(centreX - cap, yLow), Offset(centreX + cap, yLow), whisker);
      }
    }
  }

  @override
  bool shouldRepaint(_SafetyHelpfulnessPainter oldDelegate) =>
      oldDelegate.bars != bars ||
      oldDelegate.axisColor != axisColor ||
      oldDelegate.labelColor != labelColor;
}
