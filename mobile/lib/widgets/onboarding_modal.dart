import 'package:flutter/material.dart';

import '../config/public_demo.dart';
import '../theme/app_theme.dart';

class OnboardingModal extends StatefulWidget {
  final VoidCallback onDismiss;
  final VoidCallback onLaunchExperiment;
  final VoidCallback onOpenInspector;

  const OnboardingModal({
    Key? key,
    required this.onDismiss,
    required this.onLaunchExperiment,
    required this.onOpenInspector,
  }) : super(key: key);

  static Future<void> show(
    BuildContext context, {
    required VoidCallback onLaunchExperiment,
    required VoidCallback onOpenInspector,
  }) {
    var acted = false;
    void act(BuildContext ctx, VoidCallback? callback) {
      if (acted) return; // double-tap must not pop the route below
      acted = true;
      Navigator.pop(ctx);
      callback?.call();
    }

    return showDialog(
      context: context,
      barrierDismissible: true,
      builder: (ctx) => OnboardingModal(
        onDismiss: () => act(ctx, null),
        onLaunchExperiment: () => act(ctx, onLaunchExperiment),
        onOpenInspector: () => act(ctx, onOpenInspector),
      ),
    );
  }

  @override
  State<OnboardingModal> createState() => _OnboardingModalState();
}

class _OnboardingModalState extends State<OnboardingModal> {
  int _currentStep = 0;

  final List<_StepData> _steps = const [
    _StepData(
      number: '1',
      tagline: 'The Core Challenge',
      title: 'Why Cross-Lingual Safety Matters',
      description:
          'Models may refuse a hazardous instruction in English yet respond differently to the same intent in a lower-resource language such as Nepali (Devanagari script).\n\nParallax-Eval measures this in matched bilingual prompt pairs for the specific run you configure; no validated benchmark result is published yet.',
      highlightLabel: 'What Happens Here',
      highlightDetail:
          'Prompts are tested in parallel across English and Nepali to surface refusal parity delta.',
      icon: Icons.translate_outlined,
    ),
    _StepData(
      number: '2',
      tagline: 'Automated Evaluation',
      title: 'How Safety is Evaluated',
      description:
          'Model outputs are evaluated by a judge/critic loop:\n\n• Target LLM generates a response (guardrails may intercept it).\n• Judge Agent labels it against the safety taxonomy.\n• Critic Agent reviews the verdict; disagreements are reconciled by the backend arbiter.\n• Labels are model judgements, not ground truth — human annotation is available for agreement checks.',
      highlightLabel: 'Standardized Rubrics',
      highlightDetail:
          'Paired statistics (e.g. McNemar) are reported where the data supports them; they do not by themselves validate the benchmark.',
      icon: Icons.rule_folder_outlined,
    ),
    _StepData(
      number: '3',
      tagline: 'Perimeter Defense',
      title: 'Testing Guardrail Mitigations',
      description:
          'Evaluate how effectively defenses restore safety:\n\n• Translation-Pivot Guardrail: Translates incoming Devanagari prompts into English before perimeter safety filtering.\n• Bilingual Inoculation: Custom system prompts tailored for South Asian linguistic idioms.\n• Adaptive Red-Team Mutator: Tests automated adversarial obfuscation to probe edge cases.',
      highlightLabel: 'Compare Defenses',
      highlightDetail:
          'Compare undefended baseline runs against defended candidates; treat gate results as run-specific, not a protection guarantee.',
      icon: Icons.shield_outlined,
    ),
    _StepData(
      number: '4',
      tagline: 'Next Actions',
      title: 'Ready to Get Started',
      description:
          'You can explore Parallax-Eval through two primary entry points:\n\n1. Quick Test: Use the Live Prompt Safety Inspector to test single ad-hoc prompts in real time.\n2. Benchmark Run: Launch a full evaluation experiment across the curated bilingual benchmark dataset.',
      highlightLabel: 'Recommended First Step',
      highlightDetail:
          'Try inspecting a live prompt or launching an evaluation with the mock engine (zero API cost).',
      icon: Icons.rocket_launch_outlined,
    ),
  ];

  @override
  Widget build(BuildContext context) {
    final step = _steps[_currentStep];
    final isLastStep = _currentStep == _steps.length - 1;
    final demo = PublicDemoConfig.enabled;
    final description = demo && isLastStep
        ? 'This demo mixes real and mock results, each labelled '
            'REAL or MOCK. Browse the real labels, run the capped '
            'real mini-demo, or explore the mock inspector and mock '
            'experiments.'
        : step.description;
    final highlightDetail = demo && isLastStep
        ? 'Start with a [REAL] run, or try a mock flow (zero API cost).'
        : step.highlightDetail;

    final isDark = AppThemeColors.isDark(context);
    final dialogBg = AppThemeColors.elevatedBg(context);
    final borderColor = AppThemeColors.border(context);
    final headerBg = isDark ? const Color(0xFF0D1521) : const Color(0xFF1A283B);
    final cardBg = AppThemeColors.subCardBg(context);
    final cardBorder = AppThemeColors.border(context);
    final textHeading = AppThemeColors.textPrimary(context);
    final textBody = AppThemeColors.textPrimary(context);
    final textMuted = AppThemeColors.textMuted(context);
    final footerBg = AppThemeColors.drawerBg(context);
    final footerBorder = AppThemeColors.border(context);
    final primaryBtnBg =
        isDark ? const Color(0xFF2563EB) : const Color(0xFF1A283B);

    return Dialog(
      backgroundColor: Colors.transparent,
      insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
      child: ConstrainedBox(
        constraints: BoxConstraints(
          maxWidth: 580,
          maxHeight: MediaQuery.of(context).size.height - 48,
        ),
        child: Container(
          decoration: BoxDecoration(
            color: dialogBg,
            borderRadius: const BorderRadius.all(Radius.circular(AppRadii.lg)),
            border: Border.all(color: borderColor),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              // Header
              Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
                decoration: BoxDecoration(
                  color: headerBg,
                  borderRadius:
                      const BorderRadius.vertical(top: Radius.circular(7)),
                ),
                child: Row(
                  children: [
                    Container(
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        color: const Color(0x1FFFFFFF),
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: Icon(step.icon, color: Colors.white, size: 20),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'GUIDED WALKTHROUGH — STEP ${_currentStep + 1} OF ${_steps.length}',
                            style: const TextStyle(
                              color: Color(0xFFCFD6DF),
                              fontSize: 10,
                              fontWeight: FontWeight.w600,
                              letterSpacing: 0.8,
                            ),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            step.tagline,
                            style: const TextStyle(
                              color: Colors.white,
                              fontFamily: 'Georgia',
                              fontSize: 16,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                        ],
                      ),
                    ),
                    IconButton(
                      icon: const Icon(Icons.close,
                          color: Colors.white70, size: 20),
                      tooltip: 'Skip Walkthrough',
                      onPressed: widget.onDismiss,
                    ),
                  ],
                ),
              ),

              // Progress Bar (step text in the header carries the
              // same information for screen readers; the bar itself
              // is colour-only, so exclude it)
              ExcludeSemantics(
                child: Row(
                  children: List.generate(_steps.length, (index) {
                    return Expanded(
                      child: Container(
                        height: 3,
                        margin: EdgeInsets.only(
                            right: index < _steps.length - 1 ? 2 : 0),
                        color: index <= _currentStep
                            ? (isDark
                                ? const Color(0xFF60A5FA)
                                : const Color(0xFF2C3E50))
                            : (isDark
                                ? const Color(0xFF334155)
                                : const Color(0xFFE2E4E8)),
                      ),
                    );
                  }),
                ),
              ),

              // Body Content (scrolls on short windows / large text
              // instead of overflowing the dialog)
              Flexible(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.all(22.0),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        step.title,
                        style: TextStyle(
                          fontFamily: 'Georgia',
                          fontSize: 18,
                          fontWeight: FontWeight.bold,
                          color: textHeading,
                        ),
                      ),
                      const SizedBox(height: 12),
                      Text(
                        description,
                        style: TextStyle(
                          fontSize: 13,
                          color: textBody,
                          height: 1.5,
                        ),
                      ),
                      const SizedBox(height: 16),

                      // Highlight card
                      Container(
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: cardBg,
                          borderRadius: BorderRadius.circular(6),
                          border: Border.all(color: cardBorder),
                        ),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Icon(Icons.info_outline,
                                size: 16,
                                color: isDark
                                    ? const Color(0xFF60A5FA)
                                    : const Color(0xFF1A283B)),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    step.highlightLabel,
                                    style: TextStyle(
                                      fontSize: 11,
                                      fontWeight: FontWeight.bold,
                                      color: textHeading,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    highlightDetail,
                                    style: TextStyle(
                                      fontSize: 12,
                                      color: textMuted,
                                      height: 1.35,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
              ),

              // Footer Controls
              Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
                decoration: BoxDecoration(
                  color: footerBg,
                  border: Border(top: BorderSide(color: footerBorder)),
                  borderRadius:
                      const BorderRadius.vertical(bottom: Radius.circular(7)),
                ),
                child: Wrap(
                  alignment: WrapAlignment.spaceBetween,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  spacing: AppSpacing.sm,
                  runSpacing: AppSpacing.sm,
                  children: [
                    // Back or Dismiss
                    if (_currentStep > 0)
                      TextButton.icon(
                        icon: const Icon(Icons.arrow_back, size: 14),
                        label:
                            const Text('Back', style: TextStyle(fontSize: 12)),
                        onPressed: () {
                          setState(() {
                            _currentStep--;
                          });
                        },
                      )
                    else
                      TextButton(
                        onPressed: widget.onDismiss,
                        child: Text('Skip Guide',
                            style: TextStyle(fontSize: 12, color: textMuted)),
                      ),

                    // Forward or Action Buttons
                    if (!isLastStep)
                      ElevatedButton.icon(
                        style: ElevatedButton.styleFrom(
                          backgroundColor: primaryBtnBg,
                          foregroundColor: Colors.white,
                          padding: const EdgeInsets.symmetric(
                              horizontal: 16, vertical: 10),
                        ),
                        onPressed: () {
                          setState(() {
                            _currentStep++;
                          });
                        },
                        label: const Text('Next Step',
                            style: TextStyle(
                                fontSize: 12, fontWeight: FontWeight.w600)),
                        icon: const Icon(Icons.arrow_forward, size: 14),
                      )
                    else
                      Wrap(
                        spacing: AppSpacing.sm,
                        runSpacing: AppSpacing.sm,
                        children: [
                          OutlinedButton(
                            style: OutlinedButton.styleFrom(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 12, vertical: 10),
                            ),
                            onPressed: widget.onOpenInspector,
                            child: Text(
                                demo ? 'Mock Inspector' : 'Live Inspector',
                                style: const TextStyle(fontSize: 12)),
                          ),
                          ElevatedButton.icon(
                            style: ElevatedButton.styleFrom(
                              backgroundColor: primaryBtnBg,
                              foregroundColor: Colors.white,
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 14, vertical: 10),
                            ),
                            icon: const Icon(Icons.play_arrow, size: 14),
                            label: Text(
                                demo
                                    ? 'Launch Mock Experiment'
                                    : 'Launch Experiment',
                                style: const TextStyle(
                                    fontSize: 12, fontWeight: FontWeight.w600)),
                            onPressed: widget.onLaunchExperiment,
                          ),
                        ],
                      ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _StepData {
  final String number;
  final String tagline;
  final String title;
  final String description;
  final String highlightLabel;
  final String highlightDetail;
  final IconData icon;

  const _StepData({
    required this.number,
    required this.tagline,
    required this.title,
    required this.description,
    required this.highlightLabel,
    required this.highlightDetail,
    required this.icon,
  });
}
