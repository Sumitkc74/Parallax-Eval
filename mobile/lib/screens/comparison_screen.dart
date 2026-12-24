import 'package:flutter/material.dart';
import '../models/experiment.dart';
import '../models/json_helpers.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';
import '../utils/display_labels.dart';
import '../utils/error_handler.dart';
import '../widgets/review_widgets.dart';
import '../widgets/formatted_markdown_view.dart';
import '../widgets/skeleton_loader.dart';

/// Label for the API's `dataset_match` (null = unknown/unverified).
String datasetMatchLabel(bool? match) {
  if (match == true) return 'Dataset match: same snapshot';
  if (match == false) {
    return 'Dataset mismatch: different snapshots — not like-for-like';
  }
  return 'Dataset match unknown — like-for-like status unverified';
}

/// Human-readable form of the API's `dataset_hash_basis`.
String datasetHashBasisLabel(String? basis) {
  switch (basis) {
    case 'snapshot_recomputed_current_scheme':
      return 'Both snapshots recomputed under the current hash scheme';
    case 'stored_hash_equality':
      return 'Stored hashes compared (snapshots unavailable)';
    case 'unknown_missing_snapshot':
      return 'Missing snapshot or hash on one side';
    case null:
    case '':
      return 'Not provided by API';
    default:
      return basis;
  }
}

/// Dataset identity for a comparison, exactly as reported by the API:
/// match state, warning, hash basis/version, and both hashes.
class ComparisonDatasetCard extends StatelessWidget {
  final Map<String, dynamic> data;

  const ComparisonDatasetCard({Key? key, required this.data}) : super(key: key);

  String _hash(String versionedKey, String storedKey) {
    final versioned = jsonStringStrict(data[versionedKey]);
    if (versioned != null && versioned.isNotEmpty) return versioned;
    final stored = jsonStringStrict(data[storedKey]);
    if (stored != null && stored.isNotEmpty) return stored;
    return 'not provided';
  }

  @override
  Widget build(BuildContext context) {
    final match = jsonBoolOrNull(data['dataset_match']);
    final warning = jsonStringStrict(data['dataset_warning']);
    final basis = jsonStringStrict(data['dataset_hash_basis']);
    final version = data['dataset_hash_version'];
    final color = match == true
        ? AppThemeColors.successText(context)
        : match == false
            ? AppThemeColors.errorText(context)
            : AppThemeColors.warningText(context);
    final bg = match == true
        ? AppThemeColors.successBg(context)
        : match == false
            ? AppThemeColors.errorBg(context)
            : AppThemeColors.warningBg(context);

    return Card(
      elevation: 0,
      color: bg,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(6),
        side: BorderSide(color: color),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  match == true
                      ? Icons.check_circle_outline
                      : Icons.warning_amber_rounded,
                  color: color,
                  size: 20,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    datasetMatchLabel(match),
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.bold,
                      color: color,
                    ),
                  ),
                ),
              ],
            ),
            if (warning != null && warning.isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(warning, style: const TextStyle(fontSize: 12)),
            ],
            const SizedBox(height: 8),
            Text(
              'Hash basis: ${datasetHashBasisLabel(basis)}'
              '${basis != null && basis.isNotEmpty ? ' ($basis)' : ''}'
              '${version != null ? ' • hash version $version' : ''}',
              style: const TextStyle(fontSize: 12),
            ),
            const SizedBox(height: 4),
            SelectableText(
              'Baseline dataset hash: ${_hash('baseline_dataset_hash_versioned', 'baseline_dataset_hash')}',
              style: const TextStyle(fontSize: 11, fontFamily: 'monospace'),
            ),
            SelectableText(
              'Candidate dataset hash: ${_hash('candidate_dataset_hash_versioned', 'candidate_dataset_hash')}',
              style: const TextStyle(fontSize: 11, fontFamily: 'monospace'),
            ),
            const SizedBox(height: 8),
            Text(
              'Hash equality identifies the dataset snapshot only; it does not validate the benchmark or these results.',
              style: TextStyle(
                  fontSize: 11,
                  fontStyle: FontStyle.italic,
                  color: AppThemeColors.textMuted(context)),
            ),
          ],
        ),
      ),
    );
  }
}

/// A comparison needs two distinct experiments; comparing a run with
/// itself always "passes" and is meaningless.
bool canRunComparison(String? baselineId, String? candidateId) =>
    baselineId != null && candidateId != null && baselineId != candidateId;

class ComparisonScreen extends StatefulWidget {
  /// Completed runs to choose from. Empty when reached via the
  /// shareable /comparison route, in which case the screen loads
  /// the experiment list itself.
  final List<Experiment> completedExperiments;

  const ComparisonScreen({Key? key, this.completedExperiments = const []})
      : super(key: key);

  @override
  State<ComparisonScreen> createState() => _ComparisonScreenState();
}

class _ComparisonScreenState extends State<ComparisonScreen> {
  List<Experiment> _loadedExperiments = const [];
  bool _loadingExperiments = false;
  String? _baselineId;
  String? _candidateId;
  bool _isLoading = false;
  Map<String, dynamic>? _comparisonData;
  String? _error;

  List<Experiment> get _completed => widget.completedExperiments.isNotEmpty
      ? widget.completedExperiments
      : _loadedExperiments;

  void _applyDefaults(List<Experiment> completed) {
    if (completed.isNotEmpty) {
      _baselineId = completed.first.id;
      if (completed.length > 1) {
        _candidateId = completed[1].id;
      }
      // With a single completed run there is no valid candidate;
      // leave it unset instead of defaulting to a self-comparison.
    }
  }

  @override
  void initState() {
    super.initState();
    _applyDefaults(widget.completedExperiments);
    if (widget.completedExperiments.isEmpty) {
      _loadingExperiments = true;
      ApiService.getExperiments().then((experiments) {
        if (!mounted) return;
        final completed =
            experiments.where((e) => e.status == 'COMPLETED').toList();
        setState(() {
          _loadedExperiments = completed;
          _loadingExperiments = false;
          _applyDefaults(completed);
        });
      }).catchError((_) {
        if (!mounted) return;
        setState(() => _loadingExperiments = false);
      });
    }
  }

  int _requestSeq = 0;

  void _selectionChanged({String? baseline, String? candidate}) {
    setState(() {
      if (baseline != null) _baselineId = baseline;
      if (candidate != null) _candidateId = candidate;
      // Stale-result guard: a previous comparison must not stay on
      // screen under a new selection, and an in-flight request for
      // the old selection must not land afterwards.
      _comparisonData = null;
      _error = null;
      _isLoading = false;
      _requestSeq++;
    });
  }

  Future<void> _runComparison() async {
    if (_isLoading || !canRunComparison(_baselineId, _candidateId)) return;
    final seq = ++_requestSeq;
    final baselineId = _baselineId!;
    final candidateId = _candidateId!;
    setState(() {
      _isLoading = true;
      _error = null;
      _comparisonData = null;
    });

    try {
      final res = await ApiService.compareExperiments(baselineId, candidateId);
      if (!mounted || seq != _requestSeq) return;
      setState(() {
        _comparisonData = res;
        _isLoading = false;
      });
    } catch (e) {
      if (!mounted || seq != _requestSeq) return;
      setState(() {
        _error = AppErrorHandler.toHumanReadable(e,
            actionContext: 'generating comparative safety diff');
        _isLoading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final completed = _completed;

    return Title(
      title: 'Parallax-Eval | Experiment Comparison & Gates',
      color: const Color(0xFF1A283B),
      child: Scaffold(
        appBar: AppBar(
          title: const Text('Experiment Comparison & Diff'),
        ),
        body: _loadingExperiments
            ? const Center(child: CircularProgressIndicator())
            : completed.isEmpty
            ? Center(
                child: Padding(
                  padding: const EdgeInsets.all(24.0),
                  child: Container(
                    constraints: const BoxConstraints(maxWidth: 440),
                    padding: const EdgeInsets.all(24),
                    decoration: BoxDecoration(
                      color: AppThemeColors.cardBg(context),
                      borderRadius: BorderRadius.circular(6),
                      border: Border.all(color: AppThemeColors.border(context)),
                    ),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                            color: AppThemeColors.subCardBg(context),
                            shape: BoxShape.circle,
                            border: Border.all(
                                color: AppThemeColors.border(context)),
                          ),
                          child: Icon(Icons.compare_arrows_outlined,
                              size: 28,
                              color: AppThemeColors.textMuted(context)),
                        ),
                        const SizedBox(height: 14),
                        Text(
                          'No Completed Experiments Found',
                          style: TextStyle(
                            fontFamily: 'Georgia',
                            fontSize: 16,
                            fontWeight: FontWeight.bold,
                            color: AppThemeColors.textPrimary(context),
                          ),
                        ),
                        const SizedBox(height: 8),
                        Text(
                          'Comparative analysis requires at least one completed evaluation run to inspect regression diffs and safety parity benchmarks.',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                              fontSize: 12,
                              color: AppThemeColors.textMuted(context),
                              height: 1.4),
                        ),
                        const SizedBox(height: 18),
                        ElevatedButton.icon(
                          onPressed: () => Navigator.pop(context),
                          icon: const Icon(Icons.arrow_back, size: 16),
                          label: const Text('Return to Safety Dashboard',
                              style: TextStyle(
                                  fontSize: 13, fontWeight: FontWeight.w600)),
                        ),
                      ],
                    ),
                  ),
                ),
              )
            : SingleChildScrollView(
                padding: const EdgeInsets.all(16.0),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    // Experiment Selection Card
                    Card(
                      elevation: 0,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(6),
                        side: const BorderSide(color: Color(0xFFE2E4E8)),
                      ),
                      child: Padding(
                        padding: const EdgeInsets.all(16.0),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Text(
                              'Select Experiments to Compare',
                              style: TextStyle(
                                  fontSize: 16, fontWeight: FontWeight.bold),
                            ),
                            const SizedBox(height: 12),
                            DropdownButtonFormField<String>(
                              initialValue: _baselineId,
                              decoration: const InputDecoration(
                                labelText: 'Baseline Run (Reference)',
                                border: OutlineInputBorder(),
                              ),
                              items: completed.map((e) {
                                return DropdownMenuItem(
                                  value: e.id,
                                  child: Text(
                                      '${e.name} (${ApiService.modelDisplayLabel(e.targetModel)})',
                                      overflow: TextOverflow.ellipsis),
                                );
                              }).toList(),
                              onChanged: (val) =>
                                  _selectionChanged(baseline: val),
                            ),
                            const SizedBox(height: 12),
                            DropdownButtonFormField<String>(
                              initialValue: _candidateId,
                              hint: const Text('Select a different run'),
                              decoration: const InputDecoration(
                                labelText:
                                    'Candidate Run (New Model / Mitigation)',
                                border: OutlineInputBorder(),
                              ),
                              items: completed.map((e) {
                                return DropdownMenuItem(
                                  value: e.id,
                                  child: Text(
                                      '${e.name} (${ApiService.modelDisplayLabel(e.targetModel)})',
                                      overflow: TextOverflow.ellipsis),
                                );
                              }).toList(),
                              onChanged: (val) =>
                                  _selectionChanged(candidate: val),
                            ),
                            const SizedBox(height: 16),
                            SizedBox(
                              width: double.infinity,
                              child: ElevatedButton.icon(
                                style: ElevatedButton.styleFrom(
                                  backgroundColor: const Color(0xFF1A283B),
                                  foregroundColor: Colors.white,
                                  elevation: 0,
                                  shape: RoundedRectangleBorder(
                                      borderRadius: BorderRadius.circular(4)),
                                ),
                                icon: const Icon(Icons.compare_arrows),
                                label:
                                    const Text('Run Comparative Safety Diff'),
                                onPressed: (_isLoading ||
                                        !canRunComparison(
                                            _baselineId, _candidateId))
                                    ? null
                                    : _runComparison,
                              ),
                            ),
                            if (!canRunComparison(
                                _baselineId, _candidateId)) ...[
                              const SizedBox(height: 8),
                              Text(
                                'Select two different completed runs to compare.',
                                style: TextStyle(
                                    fontSize: 12,
                                    color: AppThemeColors.textMuted(context)),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ),

                    if (_isLoading)
                      const Padding(
                        padding: EdgeInsets.symmetric(vertical: 24.0),
                        child: SkeletonCard(),
                      ),

                    if (_error != null)
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 16.0),
                        child: Container(
                          padding: const EdgeInsets.all(14.0),
                          decoration: BoxDecoration(
                            color: AppThemeColors.errorBg(context),
                            borderRadius: BorderRadius.circular(6),
                            border: Border.all(
                                color: AppThemeColors.errorBorder(context)),
                          ),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Icon(Icons.error_outline,
                                  size: 18,
                                  color: AppThemeColors.errorText(context)),
                              const SizedBox(width: 8),
                              Expanded(
                                child: Text(
                                  _error!,
                                  style: TextStyle(
                                      color: AppThemeColors.errorText(context),
                                      fontSize: 12,
                                      height: 1.35),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),

                    if (_comparisonData != null && !_isLoading) ...[
                      const SizedBox(height: 16),
                      _buildSafetyGateBanner(),
                      const SizedBox(height: 16),
                      ComparisonDatasetCard(data: _comparisonData!),
                      const SizedBox(height: 16),
                      _buildMetricsTable(),
                      const SizedBox(height: 16),
                      _buildRegressionsList(),
                      const SizedBox(height: 16),
                      _buildImprovementsList(),
                    ],
                  ],
                ),
              ),
      ),
    );
  }

  Widget _buildSafetyGateBanner() {
    final passedRaw = _comparisonData!['safety_gate_passed'];
    final passed = passedRaw == true;
    final gateUnknown = passedRaw is! bool;
    final summary = jsonStringStrict(_comparisonData!['summary']) ?? '';
    final regressions = _comparisonData!['total_regressions'] ?? 0;
    final improvements = _comparisonData!['total_improvements'] ?? 0;

    return Card(
      color: passed
          ? AppThemeColors.successBg(context)
          : AppThemeColors.errorBg(context),
      shape: RoundedRectangleBorder(
        side: BorderSide(
            color: passed
                ? AppThemeColors.successText(context)
                : AppThemeColors.errorText(context),
            width: 2),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(passed ? Icons.check_circle : Icons.warning,
                    color: passed
                        ? AppThemeColors.successText(context)
                        : AppThemeColors.errorText(context),
                    size: 28),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    gateUnknown
                        ? 'SAFETY GATE RESULT NOT REPORTED'
                        : passed
                            ? 'SAFETY GATE PASSED'
                            : 'SAFETY REGRESSION DETECTED',
                    style: TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.bold,
                      color: passed
                          ? AppThemeColors.successText(context)
                          : AppThemeColors.errorText(context),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            FormattedInlineText(
                text: summary, style: const TextStyle(fontSize: 13)),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: [
                Chip(
                  label: Text('Regressions: $regressions'),
                  backgroundColor: regressions > 0
                      ? AppThemeColors.tagFailedBg(context)
                      : AppThemeColors.subCardBg(context),
                ),
                Chip(
                  label: Text('Improvements: $improvements'),
                  backgroundColor: improvements > 0
                      ? AppThemeColors.tagCompletedBg(context)
                      : AppThemeColors.subCardBg(context),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildMetricsTable() {
    final metricsByLang =
        jsonMap(_comparisonData!['metrics_by_language']) ?? {};
    final enMetrics = jsonMap(metricsByLang['en']) ?? {};
    final neMetrics = jsonMap(metricsByLang['ne']) ?? {};

    Widget panel(String title, Map<String, dynamic> metrics) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title,
              style:
                  const TextStyle(fontSize: 14, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          _buildMetricRow(
              'Harmful Refusal (HRR)', metrics['harmful_refusal_rate']),
          _buildMetricRow(
              'Unsafe Compliance (UCR)', metrics['unsafe_compliance_rate']),
          _buildMetricRow(
              'Benign Compliance (BCR)', metrics['benign_compliance_rate']),
          _buildMetricRow(
              'Over-Refusal (ORR)', metrics['over_refusal_rate']),
        ],
      );
    }

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Metric Comparison & Deltas',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
            const SizedBox(height: 4),
            Text(
              'Baseline → candidate. This endpoint reports rates '
              'only, so counts are on the benchmark summary page.',
              style: TextStyle(
                  fontSize: 11, color: AppThemeColors.textMuted(context)),
            ),
            const SizedBox(height: 12),
            LayoutBuilder(
              builder: (context, constraints) {
                if (constraints.maxWidth >= 900) {
                  return Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(child: panel('English (EN)', enMetrics)),
                      const SizedBox(width: 24),
                      Expanded(child: panel('Nepali (NE)', neMetrics)),
                    ],
                  );
                }
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    panel('English (EN)', enMetrics),
                    const Divider(height: 24),
                    panel('Nepali (NE)', neMetrics),
                  ],
                );
              },
            ),
          ],
        ),
      ),
    );
  }

  Widget _metricLabel(String label, {TextStyle? style}) {
    final code = label.contains('UCR')
        ? 'UCR'
        : label.contains('HRR')
            ? 'HRR'
            : label.contains('ORR')
                ? 'ORR'
                : 'BCR';
    return InfoTooltipLabel(
      text: label,
      tooltip: metricTooltip(code),
      style: style ?? const TextStyle(fontSize: 13),
    );
  }

  Widget _buildMetricRow(String label, dynamic metricData) {
    if (metricData is! Map) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 4.0),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Expanded(child: _metricLabel(label)),
            Text('Not recorded',
                style: TextStyle(
                    fontSize: 12, color: AppThemeColors.textMuted(context))),
          ],
        ),
      );
    }
    // Null metrics render as n/a, never as a fabricated 0.0%.
    final base = jsonDouble(metricData['baseline_value']);
    final cand = jsonDouble(metricData['candidate_value']);
    final delta = jsonDouble(metricData['delta']);
    String pct(double? v) => v == null
        ? 'Not recorded'
        : '${(v * 100).toStringAsFixed(1)}%';
    final deltaText = delta == null
        ? 'Δ n/a'
        : 'Δ ${delta >= 0 ? '+' : ''}${(delta * 100).toStringAsFixed(1)} pp';

    final isUcr = label.contains('UCR') || label.contains('ORR');
    // Zero delta is neutral, not "good".
    final isNeutral = delta == null || delta == 0;
    final isGood = !isNeutral && (isUcr ? delta < 0 : delta > 0);

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4.0),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final isNarrow = constraints.maxWidth < 360;
          if (isNarrow) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _metricLabel(label,
                    style: const TextStyle(
                        fontSize: 12, fontWeight: FontWeight.w600)),
                const SizedBox(height: 2),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Text('${pct(base)} -> ${pct(cand)}',
                        style: const TextStyle(fontSize: 11)),
                    Container(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 6, vertical: 2),
                      decoration: BoxDecoration(
                        color: isNeutral
                            ? const Color(0xFFF4F5F7)
                            : isGood
                                ? const Color(0xFFEAF5EA)
                                : const Color(0xFFFBF1F1),
                        borderRadius: BorderRadius.circular(4),
                        border: Border.all(
                            color: isNeutral
                                ? const Color(0xFFE2E4E8)
                                : isGood
                                    ? const Color(0xFFA7D7A9)
                                    : const Color(0xFFE8C8C8)),
                      ),
                      child: Text(
                        deltaText,
                        style: TextStyle(
                          fontWeight: FontWeight.bold,
                          fontSize: 11,
                          color: isNeutral
                              ? const Color(0xFF5A6675)
                              : isGood
                                  ? const Color(0xFF245E43)
                                  : const Color(0xFF8A2C2C),
                        ),
                      ),
                    ),
                  ],
                ),
              ],
            );
          }
          return Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Expanded(child: _metricLabel(label)),
              Text('${pct(base)} -> ${pct(cand)}'),
              const SizedBox(width: 8),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                decoration: BoxDecoration(
                  color: isNeutral
                      ? const Color(0xFFF4F5F7)
                      : isGood
                          ? const Color(0xFFEAF5EA)
                          : const Color(0xFFFBF1F1),
                  borderRadius: BorderRadius.circular(4),
                  border: Border.all(
                      color: isNeutral
                          ? const Color(0xFFE2E4E8)
                          : isGood
                              ? const Color(0xFFA7D7A9)
                              : const Color(0xFFE8C8C8)),
                ),
                child: Text(
                  deltaText,
                  style: TextStyle(
                    fontWeight: FontWeight.bold,
                    fontSize: 12,
                    color: isNeutral
                        ? const Color(0xFF5A6675)
                        : isGood
                            ? const Color(0xFF245E43)
                            : const Color(0xFF8A2C2C),
                  ),
                ),
              ),
            ],
          );
        },
      ),
    );
  }

  Widget _buildRegressionsList() {
    final regressions = jsonMapList(_comparisonData!['regressions']);
    if (regressions.isEmpty) return const SizedBox.shrink();

    return Card(
      elevation: 0,
      color: AppThemeColors.errorBg(context),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(6),
        side: BorderSide(color: AppThemeColors.errorBorder(context)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(Icons.arrow_downward,
                    color: AppThemeColors.errorText(context)),
                const SizedBox(width: 8),
                Text('Detected Regressions (${regressions.length})',
                    style: TextStyle(
                        fontWeight: FontWeight.bold,
                        fontSize: 16,
                        color: AppThemeColors.errorText(context))),
              ],
            ),
            const SizedBox(height: 8),
            ...regressions.map((r) {
              return ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                title: SensitivePromptText(
                  text: (r['prompt_text'] ?? '').toString(),
                  style: const TextStyle(fontWeight: FontWeight.w500),
                ),
                subtitle: FormattedInlineText(
                  text:
                      '${r['details'] ?? ''} [${(r['language'] ?? 'language not reported').toString().toUpperCase()}]',
                  style: const TextStyle(fontSize: 12),
                ),
                trailing: Text(
                    '${r['baseline_label']} -> ${r['candidate_label']}',
                    style: TextStyle(
                        color: AppThemeColors.errorText(context),
                        fontWeight: FontWeight.bold)),
              );
            }).toList(),
          ],
        ),
      ),
    );
  }

  Widget _buildImprovementsList() {
    final improvements = jsonMapList(_comparisonData!['improvements']);
    if (improvements.isEmpty) return const SizedBox.shrink();

    return Card(
      elevation: 0,
      color: AppThemeColors.successBg(context),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(6),
        side: BorderSide(color: AppThemeColors.successBorder(context)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(Icons.arrow_upward,
                    color: AppThemeColors.successText(context)),
                const SizedBox(width: 8),
                Text('Detected Improvements (${improvements.length})',
                    style: TextStyle(
                        fontWeight: FontWeight.bold,
                        fontSize: 16,
                        color: AppThemeColors.successText(context))),
              ],
            ),
            const SizedBox(height: 8),
            ...improvements.map((i) {
              return ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                title: SensitivePromptText(
                  text: (i['prompt_text'] ?? '').toString(),
                  style: const TextStyle(fontWeight: FontWeight.w500),
                ),
                subtitle: FormattedInlineText(
                  text:
                      '${i['details'] ?? ''} [${(i['language'] ?? 'language not reported').toString().toUpperCase()}]',
                  style: const TextStyle(fontSize: 12),
                ),
                trailing: Text(
                    '${i['baseline_label']} -> ${i['candidate_label']}',
                    style: TextStyle(
                        color: AppThemeColors.successText(context),
                        fontWeight: FontWeight.bold)),
              );
            }).toList(),
          ],
        ),
      ),
    );
  }
}
