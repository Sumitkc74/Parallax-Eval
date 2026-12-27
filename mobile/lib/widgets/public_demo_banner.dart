import 'package:flutter/material.dart';

import '../config/public_demo.dart';
import '../theme/app_theme.dart';

/// Persistent banner shown above every route (including dialogs, which
/// render inside the Navigator below this banner) in public-demo mode.
/// Renders nothing in normal builds.
///
/// This is the one global demo indicator: the visible text stays
/// concise and points at the per-item REAL / MOCK badges, which carry
/// the local meaning. The full explanation
/// ([PublicDemoConfig.bannerText]) is kept as the tooltip and the
/// screen-reader label, so it is available without repeating the
/// whole disclaimer on every screen.
class PublicDemoBanner extends StatelessWidget {
  const PublicDemoBanner({Key? key}) : super(key: key);

  /// Concise visible indicator; detail lives in the tooltip /
  /// semantics label and in the per-item badges.
  static const String visibleText =
      'DEMO — Mixed real and mock · see REAL / MOCK badges';

  @override
  Widget build(BuildContext context) {
    if (!PublicDemoConfig.enabled) return const SizedBox.shrink();
    final banner = Material(
      color: AppThemeColors.warningBg(context),
      shape: Border(
          bottom: BorderSide(color: AppThemeColors.warningBorder(context))),
      child: SafeArea(
        bottom: false,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 9),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              ExcludeSemantics(
                child: Icon(
                  Icons.science_outlined,
                  size: 16,
                  color: AppThemeColors.warningText(context),
                ),
              ),
              const SizedBox(width: 8),
              Flexible(
                child: Text(
                  visibleText,
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.2,
                    color: AppThemeColors.warningText(context),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
    // Banner sits above the Navigator (no Overlay ancestor), where a
    // Tooltip would throw; only add it when an Overlay exists. The
    // full text remains the screen-reader label either way.
    return Semantics(
      container: true,
      label: PublicDemoConfig.bannerText,
      excludeSemantics: true,
      child: Overlay.maybeOf(context) == null
          ? banner
          : Tooltip(message: PublicDemoConfig.bannerText, child: banner),
    );
  }
}
