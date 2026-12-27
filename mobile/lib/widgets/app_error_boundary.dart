import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import '../theme/theme_controller.dart';

/// Friendly fallback shown instead of a blank screen when a widget
/// fails to build. Uses the app theme (light and dark) and plain
/// English; the technical error details are never shown.
class AppErrorBoundaryWidget extends StatelessWidget {
  final FlutterErrorDetails details;

  /// Restarts the app UI. Wired in main() to re-run the root widget;
  /// without it the reload button would be a no-op.
  final VoidCallback? onReload;

  const AppErrorBoundaryWidget({Key? key, required this.details, this.onReload})
      : super(key: key);

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: AppTheme.lightTheme,
      darkTheme: AppTheme.darkTheme,
      themeMode: ThemeController.instance.themeMode,
      home: Builder(
        builder: (context) => Scaffold(
          backgroundColor: AppThemeColors.scaffoldBg(context),
          // Scrollable so large text or a short window cannot clip
          // the message or the reload button.
          body: SingleChildScrollView(
            padding: const EdgeInsets.all(AppSpacing.xxl),
            child: Center(
              child: Container(
                constraints: const BoxConstraints(maxWidth: 480),
                padding: const EdgeInsets.all(AppSpacing.xxl),
                decoration: BoxDecoration(
                  color: AppThemeColors.cardBg(context),
                  borderRadius: AppRadii.card,
                  border: Border.all(color: AppThemeColors.border(context)),
                ),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.warning_amber_rounded,
                        size: 40, color: AppThemeColors.warningBorder(context)),
                    const SizedBox(height: AppSpacing.lg),
                    // liveRegion: the error is announced as soon as
                    // this fallback replaces the failed screen.
                    Semantics(
                      liveRegion: true,
                      header: true,
                      child: Text(
                        'Visual Display Error',
                        style: TextStyle(
                          fontFamily: 'Georgia',
                          fontSize: 18,
                          fontWeight: FontWeight.bold,
                          color: AppThemeColors.textPrimary(context),
                        ),
                      ),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    Text(
                      'A rendering issue occurred while displaying this view. Reloading restarts the interface; unsaved form input may be lost.',
                      textAlign: TextAlign.center,
                      style: TextStyle(
                          fontSize: 13,
                          color: AppThemeColors.textMuted(context),
                          height: 1.4),
                    ),
                    const SizedBox(height: AppSpacing.xl),
                    ElevatedButton(
                      onPressed: onReload,
                      child: const Text('Reload Interface'),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
