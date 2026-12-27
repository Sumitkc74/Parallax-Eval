import 'package:flutter/material.dart';

import '../config/public_demo.dart';
import '../theme/app_theme.dart';

/// Persistent banner shown above every route (including dialogs, which
/// render inside the Navigator below this banner) in public-demo mode.
/// Renders nothing in normal builds.
class PublicDemoBanner extends StatelessWidget {
  const PublicDemoBanner({Key? key}) : super(key: key);

  @override
  Widget build(BuildContext context) {
    if (!PublicDemoConfig.enabled) return const SizedBox.shrink();
    return Semantics(
      container: true,
      child: Material(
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
                const SizedBox(width: AppSpacing.sm),
                Flexible(
                  child: Text(
                    PublicDemoConfig.bannerText,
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
      ),
    );
  }
}
