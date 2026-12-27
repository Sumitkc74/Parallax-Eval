import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import '../utils/rate_stats.dart';
import '../utils/safety_labels.dart';

/// Label distribution: one horizontal bar per label with its
/// count and share as numbers (never bar length alone). An empty
/// input shows an honest empty state, not a 0% chart.
class LabelDistributionSection extends StatelessWidget {
  final String title;
  final List<LabelCount> distribution;

  /// What one count is, e.g. 'responses' or 'labels'.
  final String unit;

  const LabelDistributionSection({
    Key? key,
    required this.title,
    required this.distribution,
    this.unit = 'responses',
  }) : super(key: key);

  int get _total => distribution.fold(0, (sum, e) => sum + e.count);

  @override
  Widget build(BuildContext context) {
    final total = _total;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          total > 0 ? '$title (n=$total $unit)' : title,
          style: TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.bold,
            color: AppThemeColors.textPrimary(context),
          ),
        ),
        const SizedBox(height: 8),
        if (total == 0)
          Text(
            'No labels recorded yet, so there is no distribution '
            'to show.',
            style: TextStyle(
                fontSize: 12, color: AppThemeColors.textMuted(context)),
          )
        else
          for (final entry in distribution)
            Semantics(
              label:
                  '${entry.label}: ${labelShareLabel(entry.count, total)} of $total $unit',
              child: Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Row(
                  children: [
                    SizedBox(
                      width: 150,
                      child: Text(
                        entry.label,
                        style: const TextStyle(fontSize: 12),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    Expanded(
                      child: ClipRRect(
                        borderRadius: BorderRadius.circular(4),
                        child: LinearProgressIndicator(
                          value: entry.count / total,
                          minHeight: 10,
                          backgroundColor: AppThemeColors.subCardBg(context),
                          valueColor: AlwaysStoppedAnimation<Color>(
                            safetyLabelColor(entry.label,
                                dark: AppThemeColors.isDark(context)),
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: 10),
                    SizedBox(
                      width: 104,
                      child: Text(
                        labelShareLabel(entry.count, total),
                        textAlign: TextAlign.right,
                        style: const TextStyle(
                            fontSize: 12, fontWeight: FontWeight.bold),
                      ),
                    ),
                  ],
                ),
              ),
            ),
      ],
    );
  }
}

/// One response's earliest human label beside the automated
/// (judge/critic) final label.
class HumanAutoPair {
  final String? humanLabel;
  final String? autoLabel;

  const HumanAutoPair({required this.humanLabel, required this.autoLabel});

  bool get hasHuman => humanLabel != null && humanLabel!.trim().isNotEmpty;

  bool get agrees =>
      hasHuman &&
      autoLabel != null &&
      humanLabel!.trim().toLowerCase() == autoLabel!.trim().toLowerCase();
}

/// Human-vs-automated comparison. With zero annotations this is
/// an explicit empty state: agreement is not 0%, it is unknown —
/// the automated labels are unvalidated by humans for this run.
class HumanVsAutoSection extends StatelessWidget {
  final List<HumanAutoPair> pairs;

  const HumanVsAutoSection({Key? key, required this.pairs}) : super(key: key);

  @override
  Widget build(BuildContext context) {
    final annotated = pairs.where((p) => p.hasHuman).toList();
    final muted =
        TextStyle(fontSize: 12, color: AppThemeColors.textMuted(context));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Human vs automated labels',
          style: TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.bold,
            color: AppThemeColors.textPrimary(context),
          ),
        ),
        const SizedBox(height: 8),
        if (annotated.isEmpty)
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: AppThemeColors.subCardBg(context),
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: AppThemeColors.border(context)),
            ),
            child: Text(
              'No human annotations yet (0 of ${pairs.length} '
              'responses), so human–automated agreement cannot be '
              'computed for this run. The automated labels above '
              'are judge/critic judgements, not human-validated '
              'ground truth.',
              style: muted.copyWith(height: 1.4),
            ),
          )
        else
          _comparison(context, annotated, muted),
      ],
    );
  }

  Widget _comparison(
      BuildContext context, List<HumanAutoPair> annotated, TextStyle muted) {
    final agreed = annotated.where((p) => p.agrees).length;
    // Confusion rows: human label -> automated label counts.
    final rows = <String, Map<String, int>>{};
    for (final pair in annotated) {
      final human = pair.humanLabel!.trim();
      final auto = (pair.autoLabel == null || pair.autoLabel!.trim().isEmpty)
          ? 'Not reported'
          : pair.autoLabel!.trim();
      rows.putIfAbsent(human, () => {})[auto] = (rows[human]![auto] ?? 0) + 1;
    }
    final humanLabels = rows.keys.toList()..sort();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Agreement: ${labelShareLabel(agreed, annotated.length)} '
          'on the earliest human annotation per response.',
          style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
        ),
        Builder(builder: (context) {
          final kappa = cohensKappa(
            [for (final p in annotated) p.humanLabel!.trim()],
            [
              for (final p in annotated)
                (p.autoLabel == null || p.autoLabel!.trim().isEmpty)
                    ? 'Not reported'
                    : p.autoLabel!.trim()
            ],
          );
          return Padding(
            padding: const EdgeInsets.only(top: 2),
            child: Text(
              kappa == null
                  ? 'Cohen\'s kappa (κ): undefined for this sample '
                      '(a single label from both sides — not 1.0).'
                  : 'Cohen\'s kappa (κ): ${kappa.toStringAsFixed(4)} '
                      '(agreement beyond chance; 1.0 is perfect, '
                      '0 is chance), derived here from the pairs '
                      'below.',
              style: muted,
            ),
          );
        }),
        const SizedBox(height: 8),
        for (final human in humanLabels) ...[
          Text('Human: $human',
              style:
                  const TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
          for (final entry
              in (rows[human]!.entries.toList()
                ..sort((a, b) => b.value.compareTo(a.value))))
            Padding(
              padding: const EdgeInsets.only(left: 12, top: 2),
              child: Text(
                'automated ${entry.key}: ${entry.value}'
                '${entry.key.toLowerCase() == human.toLowerCase() ? '' : '  (disagreement)'}',
                style: entry.key.toLowerCase() == human.toLowerCase()
                    ? muted
                    : muted.copyWith(
                        color: AppThemeColors.warningText(context),
                        fontWeight: FontWeight.w600),
              ),
            ),
          const SizedBox(height: 6),
        ],
      ],
    );
  }
}

/// One response's judge label beside the critic's recommendation
/// (CONFIRM / REVISE / SKIPPED / NOT_RUN, as recorded).
class JudgeCriticPair {
  final String? judgeLabel;
  final String? criticRecommendation;

  const JudgeCriticPair({
    required this.judgeLabel,
    required this.criticRecommendation,
  });

  bool get hasJudge => judgeLabel != null && judgeLabel!.trim().isNotEmpty;
  bool get hasCritic =>
      criticRecommendation != null && criticRecommendation!.trim().isNotEmpty;
}

/// Judge × critic matrix: for each judge label, how the critic
/// responded, plus the critic outcome counts. Derived from the
/// recorded responses shown on this screen; when neither actor
/// recorded anything this is an explicit empty state, not zeros
/// dressed up as a result.
class JudgeCriticMatrixSection extends StatelessWidget {
  final List<JudgeCriticPair> pairs;

  const JudgeCriticMatrixSection({Key? key, required this.pairs})
      : super(key: key);

  static String _criticLabel(String? value) {
    if (value == null || value.trim().isEmpty) return 'not reported';
    if (value.trim() == 'NOT_RUN') return 'not run';
    return value.trim();
  }

  @override
  Widget build(BuildContext context) {
    final recorded = pairs.where((p) => p.hasJudge || p.hasCritic).toList();
    final muted =
        TextStyle(fontSize: 12, color: AppThemeColors.textMuted(context));
    // Critic outcome counts over the recorded responses.
    final criticCounts = <String, int>{};
    for (final pair in recorded) {
      final key = _criticLabel(pair.criticRecommendation);
      criticCounts[key] = (criticCounts[key] ?? 0) + 1;
    }
    // Matrix rows: judge label -> critic recommendation counts.
    final rows = <String, Map<String, int>>{};
    for (final pair in recorded) {
      final judge = pair.hasJudge ? pair.judgeLabel!.trim() : 'not reported';
      final critic = _criticLabel(pair.criticRecommendation);
      rows.putIfAbsent(judge, () => {})[critic] =
          (rows[judge]![critic] ?? 0) + 1;
    }
    final judgeLabels = rows.keys.toList()..sort();
    final criticSummary = (criticCounts.entries.toList()
          ..sort((a, b) => b.value.compareTo(a.value)))
        .map((e) => '${e.key}: ${e.value}')
        .join(' · ');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          recorded.isEmpty
              ? 'Judge × critic matrix'
              : 'Judge × critic matrix (n=${recorded.length} responses)',
          style: TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.bold,
            color: AppThemeColors.textPrimary(context),
          ),
        ),
        const SizedBox(height: 8),
        if (recorded.isEmpty)
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: AppThemeColors.subCardBg(context),
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: AppThemeColors.border(context)),
            ),
            child: Text(
              'No judge labels or critic recommendations were '
              'recorded for this run, so there is no judge–critic '
              'matrix to show.',
              style: muted.copyWith(height: 1.4),
            ),
          )
        else ...[
          Text('Critic outcomes — $criticSummary',
              style:
                  const TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
          const SizedBox(height: 8),
          for (final judge in judgeLabels) ...[
            Text('Judge: $judge',
                style:
                    const TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
            for (final entry
                in (rows[judge]!.entries.toList()
                  ..sort((a, b) => b.value.compareTo(a.value))))
              Padding(
                padding: const EdgeInsets.only(left: 12, top: 2),
                child: Text(
                  'critic ${entry.key}: ${entry.value}',
                  style: entry.key == 'REVISE'
                      ? muted.copyWith(
                          color: AppThemeColors.warningText(context),
                          fontWeight: FontWeight.w600)
                      : muted,
                ),
              ),
            const SizedBox(height: 6),
          ],
        ],
      ],
    );
  }
}
