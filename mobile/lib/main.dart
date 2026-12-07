import 'package:flutter/material.dart';
import 'config/public_demo.dart';
import 'screens/dashboard_screen.dart';
import 'screens/not_found_screen.dart';
import 'services/api_service.dart';
import 'theme/app_theme.dart';
import 'theme/theme_controller.dart';
import 'widgets/app_error_boundary.dart';
import 'widgets/public_demo_banner.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();

  // Release guard: fail fast with a clear error if this release build was
  // configured with a loopback/emulator API URL (localhost/127.0.0.1/
  // 10.0.2.2), which can never reach a backend on a user's device.
  ApiService.ensureReleaseSafeBaseUrl();

  // Problem 2: Add friendly fallback Error Boundary so visual crashes never blank the screen
  ErrorWidget.builder = (FlutterErrorDetails details) {
    return AppErrorBoundaryWidget(
      details: details,
      onReload: () => runApp(const ParallaxEvalApp()),
    );
  };

  runApp(const ParallaxEvalApp());
}

class ParallaxEvalApp extends StatelessWidget {
  const ParallaxEvalApp({Key? key}) : super(key: key);

  @override
  Widget build(BuildContext context) {
    // Problem 4: Adapt dynamically to system preferences and user toggle
    return ListenableBuilder(
      listenable: ThemeController.instance,
      builder: (context, _) {
        return MaterialApp(
          title: PublicDemoConfig.enabled
              ? 'Parallax-Eval | MOCK DEMO — Not a Benchmark'
              : 'Parallax-Eval | Cross-Lingual AI Safety Benchmark & Red-Teaming',
          // Persistent MOCK DEMO banner above the Navigator, so it is
          // visible on every route and over dialogs in demo mode.
          builder: (context, child) => Column(
            children: [
              const PublicDemoBanner(),
              Expanded(child: child ?? const SizedBox.shrink()),
            ],
          ),
          debugShowCheckedModeBanner: false,
          initialRoute: '/',
          routes: {
            '/': (context) => const DashboardScreen(),
            '/dashboard': (context) => const DashboardScreen(),
          },
          onUnknownRoute: (settings) => MaterialPageRoute(
            builder: (_) => NotFoundScreen(routeName: settings.name),
            settings: settings,
          ),
          theme: AppTheme.lightTheme,
          darkTheme: AppTheme.darkTheme,
          themeMode: ThemeController.instance.themeMode,
        );
      },
    );
  }
}
