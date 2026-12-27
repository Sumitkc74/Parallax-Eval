import 'package:flutter/material.dart';

import '../models/experiment.dart';
import '../theme/app_theme.dart';

/// REAL / MOCK badge for one experiment in the mixed demo.
///
/// The label comes from [Experiment.demoBadgeLabel]
/// (`config.demo_kind`, then `config.provider_mode`, then the
/// [REAL] / [Demo mock] name prefix). With
/// [showUnknownAsMock] (the public demo, where every row must be
/// labelled) an unidentified row falls back to MOCK — never to
/// REAL. Outside the demo an unidentified row shows no badge, so
/// normal builds are unchanged. Colours/sizing reuse the existing
/// status-badge tokens and shape.
class DemoKindBadge extends StatelessWidget {
  final Experiment experiment;
  final bool showUnknownAsMock;

  const DemoKindBadge({
    Key? key,
    required this.experiment,
    this.showUnknownAsMock = false,
  }) : super(key: key);

  @override
  Widget build(BuildContext context) {
    final label =
        experiment.demoBadgeLabel ?? (showUnknownAsMock ? 'MOCK' : null);
    if (label == null) return const SizedBox.shrink();
    final isReal = label == 'REAL';
    final fg = isReal
        ? AppThemeColors.successText(context)
        : AppThemeColors.warningText(context);
    // Stronger than colour alone: distinct icon (verified check
    // vs flask), heavier border, and a tooltip/semantics label
    // spelling out what the badge means.
    // Local meaning only: the global demo banner carries the
    // mixed real/mock disclaimer, so the badge does not repeat it.
    return Tooltip(
      message: isReal
          ? 'REAL — recorded result (raw responses may be withheld)'
          : 'MOCK — simulated data, not a recorded result',
      child: Semantics(
        label: isReal ? 'Real data' : 'Mock data',
        // One announcement only: without this the visible
        // REAL/MOCK text is read again after the label.
        excludeSemantics: true,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
          decoration: BoxDecoration(
            color: isReal
                ? AppThemeColors.successBg(context)
                : AppThemeColors.warningBg(context),
            borderRadius: AppRadii.badge,
            border: Border.all(
              color: isReal
                  ? AppThemeColors.successBorder(context)
                  : AppThemeColors.warningBorder(context),
              width: 1.5,
            ),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                isReal ? Icons.verified_outlined : Icons.science_outlined,
                size: 12,
                color: fg,
              ),
              const SizedBox(width: 4),
              Text(
                label,
                style: TextStyle(
                  fontSize: 10,
                  fontWeight: FontWeight.bold,
                  color: fg,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
