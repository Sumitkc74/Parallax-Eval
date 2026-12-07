import 'package:flutter/material.dart';

import '../config/public_demo.dart';

/// Persistent banner shown above every route (including dialogs, which
/// render inside the Navigator below this banner) in public-demo mode.
/// Renders nothing in normal builds.
class PublicDemoBanner extends StatelessWidget {
  const PublicDemoBanner({Key? key}) : super(key: key);

  @override
  Widget build(BuildContext context) {
    if (!PublicDemoConfig.enabled) return const SizedBox.shrink();
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Material(
      color: isDark ? const Color(0xFF7D5518) : const Color(0xFFFFF3CD),
      child: SafeArea(
        bottom: false,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(
                Icons.science_outlined,
                size: 16,
                color: isDark ? Colors.white : const Color(0xFF664D03),
              ),
              const SizedBox(width: 8),
              Flexible(
                child: Text(
                  PublicDemoConfig.bannerText,
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    fontSize: 12.5,
                    fontWeight: FontWeight.bold,
                    color: isDark ? Colors.white : const Color(0xFF664D03),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
