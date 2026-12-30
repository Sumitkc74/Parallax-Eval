import 'package:flutter/material.dart';

import '../services/published_results.dart';
import '../theme/app_theme.dart';

/// One forest-plot row: a paired effect estimate with its 95%
/// confidence interval, in percentage points (pp).
class PairedEffectCiRow {
  const PairedEffectCiRow({
    required this.rowKey,
    required this.label,
    required this.estimatePp,
    required this.ciLowPp,
    required this.ciHighPp,
  });

  final String rowKey;
  final String label;
  final double estimatePp;
  final double ciLowPp;
  final double ciHighPp;

  bool get crossesZero => ciLowPp <= 0 && ciHighPp >= 0;

  String get valueLabel => '${formatSignedPp(estimatePp)} (95% CI '
      '${formatSignedPp(ciLowPp)} to ${formatSignedPp(ciHighPp)})';
}

/// Signed percentage-point label, e.g. `-13 pp`, `+5 pp`, `0 pp`.
String formatSignedPp(double pp) {
  final rounded = pp.roundToDouble();
  final magnitude = (pp - rounded).abs() < 0.05
      ? rounded.abs().toInt().toString()
      : pp.abs().toStringAsFixed(1);
  final sign = pp > 0.05
      ? '+'
      : pp < -0.05
          ? '-'
          : '';
  return '$sign$magnitude pp';
}

/// Converts one recorded disparity-change entry to the UI's one
/// gap direction, EN−NE. The bundled asset records the change in
/// the signed NE-minus-EN gap (see its `definition`), so the
/// estimate is negated and the interval bounds are negated and
/// swapped. An asset already recording EN-minus-NE passes
/// through unchanged. Returns null when the
/// entry lacks a numeric estimate or interval.
({double estimatePp, double ciLowPp, double ciHighPp})?
    enMinusNeDisparityChangePp(Map<dynamic, dynamic> entry) {
  final estimate = entry['disparity_change'];
  final ci = entry['paired_difference_95ci'];
  if (estimate is! num || ci is! List || ci.length != 2) return null;
  final low = ci[0];
  final high = ci[1];
  if (low is! num || high is! num) return null;
  final definition = '${entry['definition'] ?? ''}';
  final recordedNeMinusEn = definition.contains('NE-minus-EN') ||
      definition.contains('NE−EN') ||
      definition.contains('NE-EN');
  if (!recordedNeMinusEn) {
    return (
      estimatePp: estimate.toDouble() * 100,
      ciLowPp: low.toDouble() * 100,
      ciHighPp: high.toDouble() * 100,
    );
  }
  return (
    estimatePp: -estimate.toDouble() * 100,
    ciLowPp: -high.toDouble() * 100,
    ciHighPp: -low.toDouble() * 100,
  );
}

/// Forest-plot rows from the published asset's `paired_effects`
/// block: unsafe-compliance and over-refusal paired effects
/// (defence minus baseline; pooled, English, Nepali), then the
/// formal language-gap change for each metric in EN−NE
/// direction. Missing entries are skipped, never zero-filled.
List<PairedEffectCiRow> pairedEffectCiRows(PublishedBenchmark published) {
  final block = published.pairedEffects;
  final rows = <PairedEffectCiRow>[];
  const metricNames = {
    'ucr': 'Unsafe compliance (UCR)',
    'orr': 'Over-refusal (ORR)',
  };
  const scopeNames = {
    'pooled': 'English + Nepali pooled',
    'en': 'English',
    'ne': 'Nepali',
  };
  final effects = block['effects'];
  if (effects is Map) {
    for (final metric in metricNames.keys) {
      for (final scope in scopeNames.keys) {
        final key = '${metric}_$scope';
        final entry = effects[key];
        if (entry is! Map) continue;
        final estimate = entry['risk_difference_defence_minus_baseline'];
        final ci = entry['paired_difference_95ci'];
        if (estimate is! num || ci is! List || ci.length != 2) continue;
        final low = ci[0];
        final high = ci[1];
        if (low is! num || high is! num) continue;
        rows.add(PairedEffectCiRow(
          rowKey: key,
          label: '${metricNames[metric]}, ${scopeNames[scope]}',
          estimatePp: estimate.toDouble() * 100,
          ciLowPp: low.toDouble() * 100,
          ciHighPp: high.toDouble() * 100,
        ));
      }
    }
  }
  final disparity = block['disparity_change'];
  if (disparity is Map) {
    for (final metric in metricNames.keys) {
      final entry = disparity[metric];
      if (entry is! Map) continue;
      final converted = enMinusNeDisparityChangePp(entry);
      if (converted == null) continue;
      rows.add(PairedEffectCiRow(
        rowKey: 'disparity-$metric',
        label: '${metricNames[metric]} language-gap change '
            '(EN−NE, defence minus baseline)',
        estimatePp: converted.estimatePp,
        ciLowPp: converted.ciLowPp,
        ciHighPp: converted.ciHighPp,
      ));
    }
  }
  return rows;
}

/// Forest-style confidence-interval plot for paired effects.
///
/// Each row shows the point estimate (teal dot, the defence
/// colour used across the benchmark page) and its 95% CI
/// (indigo whisker with end caps, the baseline colour) on one
/// shared percentage-point scale with a marked zero line, so
/// intervals crossing zero are visible at a glance. Every row
/// also carries its exact value as visible text, and the whole
/// plot has one semantics summary listing every row — the text
/// alternative for screen readers. No chart dependency: rows are
/// plain positioned containers, so the plot reflows at phone
/// widths instead of shrinking fixed-size canvas text.
class PairedEffectCiPlot extends StatelessWidget {
  const PairedEffectCiPlot({Key? key, required this.rows}) : super(key: key);

  final List<PairedEffectCiRow> rows;

  /// Same arm colours as the benchmark bar charts: baseline
  /// indigo (interval), defence teal (point estimate, which is
  /// defence minus baseline).
  static const Color intervalColor = Color(0xFF3949AB);
  static const Color estimateColor = Color(0xFF00897B);

  @override
  Widget build(BuildContext context) {
    if (rows.isEmpty) {
      return Text(
        'Paired effect confidence intervals are not recorded in '
        'the bundled asset.',
        style: AppTypography.metadata(context).copyWith(fontSize: 13),
      );
    }
    var domainLow = 0.0;
    var domainHigh = 0.0;
    for (final row in rows) {
      if (row.ciLowPp < domainLow) domainLow = row.ciLowPp;
      if (row.ciHighPp > domainHigh) domainHigh = row.ciHighPp;
    }
    // Pad, then round outward to a multiple of 5 pp so ticks
    // land on round values.
    domainLow = ((domainLow - 2) / 5).floor() * 5.0;
    domainHigh = ((domainHigh + 2) / 5).ceil() * 5.0;
    if (domainHigh - domainLow < 10) {
      domainLow -= 5;
      domainHigh += 5;
    }
    final step = domainHigh - domainLow > 40 ? 10.0 : 5.0;
    final ticks = <double>[
      for (var t = domainLow; t <= domainHigh + 0.001; t += step) t,
    ];
    final labelStyle = TextStyle(
      fontSize: 12.5,
      fontWeight: FontWeight.w600,
      color: AppThemeColors.textPrimary(context),
    );
    final valueStyle = AppTypography.metadata(context).copyWith(fontSize: 12.5);
    final summary = 'Forest plot of paired effects with 95 percent '
        'confidence intervals, in percentage points, defence '
        'minus baseline. '
        '${rows.map((r) => '${r.label}: ${r.valueLabel}'
            '${r.crossesZero ? ', interval crosses zero' : ''}.').join(' ')}';
    return Semantics(
      container: true,
      label: summary,
      child: ExcludeSemantics(
        child: Container(
          key: const ValueKey('paired-effect-ci-plot'),
          width: double.infinity,
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: AppThemeColors.subCardBg(context),
            borderRadius: BorderRadius.circular(6),
            border: Border.all(color: AppThemeColors.border(context)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Wrap(
                spacing: 14,
                runSpacing: 6,
                children: [
                  _legendItem(
                    context,
                    marker: Container(
                      width: 11,
                      height: 11,
                      decoration: const BoxDecoration(
                        color: estimateColor,
                        shape: BoxShape.circle,
                      ),
                    ),
                    label: 'Paired effect (defence − baseline)',
                  ),
                  _legendItem(
                    context,
                    marker: Container(
                      width: 22,
                      height: 3,
                      color: intervalColor,
                    ),
                    label: '95% confidence interval',
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Text(
                'Left of zero means lower in the defence arm; an '
                'interval crossing zero is not clear evidence of '
                'a change. Exact values are listed with each row.',
                style: valueStyle,
              ),
              for (final row in rows) ...[
                const SizedBox(height: 12),
                Wrap(
                  key: ValueKey('ci-plot-row-${row.rowKey}'),
                  spacing: 8,
                  runSpacing: 2,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Text(row.label, style: labelStyle),
                    Text(row.valueLabel, style: valueStyle),
                  ],
                ),
                const SizedBox(height: 4),
                _plotRow(context, row, domainLow, domainHigh),
              ],
              const SizedBox(height: 6),
              _axis(context, ticks, domainLow, domainHigh),
            ],
          ),
        ),
      ),
    );
  }

  Widget _legendItem(BuildContext context,
      {required Widget marker, required String label}) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        marker,
        const SizedBox(width: 6),
        Flexible(
          child: Text(
            label,
            style: TextStyle(
              fontSize: 12.5,
              fontWeight: FontWeight.w600,
              color: AppThemeColors.textPrimary(context),
            ),
          ),
        ),
      ],
    );
  }

  double _fraction(double pp, double domainLow, double domainHigh) =>
      ((pp - domainLow) / (domainHigh - domainLow)).clamp(0.0, 1.0);

  Widget _plotRow(BuildContext context, PairedEffectCiRow row, double domainLow,
      double domainHigh) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final width = constraints.maxWidth;
        double x(double pp) => _fraction(pp, domainLow, domainHigh) * width;
        final lowX = x(row.ciLowPp);
        final highX = x(row.ciHighPp);
        final estimateX = x(row.estimatePp);
        final zeroX = x(0);
        return SizedBox(
          height: 24,
          width: width,
          child: Stack(
            clipBehavior: Clip.none,
            children: [
              // Zero line, behind the interval.
              Positioned(
                left: zeroX - 0.75,
                top: 0,
                child: Container(
                  width: 1.5,
                  height: 24,
                  color: AppThemeColors.textMuted(context),
                ),
              ),
              // Confidence interval whisker.
              Positioned(
                left: lowX,
                top: 10.5,
                child: Container(
                  width: (highX - lowX).clamp(0.0, width),
                  height: 3,
                  color: intervalColor,
                ),
              ),
              for (final capX in [lowX, highX])
                Positioned(
                  left: capX - 1,
                  top: 6,
                  child: Container(
                    width: 2,
                    height: 12,
                    color: intervalColor,
                  ),
                ),
              // Point estimate.
              Positioned(
                left: estimateX - 5.5,
                top: 6.5,
                child: Container(
                  width: 11,
                  height: 11,
                  decoration: BoxDecoration(
                    color: estimateColor,
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: AppThemeColors.subCardBg(context),
                      width: 1.5,
                    ),
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }

  Widget _axis(BuildContext context, List<double> ticks, double domainLow,
      double domainHigh) {
    final tickStyle = AppTypography.metadata(context).copyWith(fontSize: 11);
    return LayoutBuilder(
      builder: (context, constraints) {
        final width = constraints.maxWidth;
        return SizedBox(
          height: 18,
          width: width,
          child: Stack(
            clipBehavior: Clip.none,
            children: [
              for (final tick in ticks)
                Positioned(
                  // Centre each label on its tick, clamped so the
                  // end labels stay inside the plot at phone width.
                  left: (_fraction(tick, domainLow, domainHigh) * width - 24)
                      .clamp(0.0, (width - 48).clamp(0.0, width)),
                  top: 0,
                  width: 48,
                  child: Text(
                    formatSignedPp(tick),
                    style: tick == 0
                        ? tickStyle.copyWith(fontWeight: FontWeight.w700)
                        : tickStyle,
                    textAlign: TextAlign.center,
                  ),
                ),
            ],
          ),
        );
      },
    );
  }
}
