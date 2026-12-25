import 'package:flutter/material.dart';

import '../config/app_version.dart';
import '../theme/app_theme.dart';

/// How Parallax-Eval is put together, drawn from widgets only
/// (no external assets): the evaluation pipeline, where REAL and
/// MOCK data diverge, and which parts are UI vs API vs storage.
/// This describes the system; it reports no results.
class ArchitectureScreen extends StatelessWidget {
  const ArchitectureScreen({Key? key}) : super(key: key);

  @override
  Widget build(BuildContext context) {
    final muted = TextStyle(
        fontSize: 12, height: 1.45, color: AppThemeColors.textMuted(context));
    return Title(
      title: 'Parallax-Eval | How It Works (Architecture)',
      color: AppThemeColors.primarySlate(context),
      child: Scaffold(
      appBar: AppBar(title: const Text('How It Works (Architecture)')),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 980),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Evaluation pipeline',
                  style: TextStyle(
                    fontFamily: 'Georgia',
                    fontSize: 18,
                    fontWeight: FontWeight.bold,
                    color: AppThemeColors.textPrimary(context),
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  'Each behaviour is asked in English and Nepali. '
                  'The same prompt pair, target model and judge '
                  'produce the two labels whose agreement (or '
                  'divergence) is the measurement.',
                  style: muted,
                ),
                const SizedBox(height: 16),
                const _FlowDiagram(),
                const SizedBox(height: 24),
                _section(context, 'REAL vs MOCK paths', [
                  _pathRow(
                    context,
                    'REAL',
                    'Precomputed benchmark labels from recorded '
                        'runs (raw responses withheld) and the '
                        'capped real mini-run on the owner\'s key. '
                        'Badged REAL with a check mark.',
                  ),
                  _pathRow(
                    context,
                    'MOCK',
                    'Offline simulated models for exploring the '
                        'flows. Badged MOCK with a flask icon; '
                        'mock numbers are never benchmark results.',
                  ),
                ]),
                _section(context, 'Layers', [
                  _layerRow(context, 'This app (Flutter web)',
                      'Dashboard, benchmark summary, inspector, '
                          'comparison, red-team and governance '
                          'screens. App ${AppVersion.labelWithReleaseDate}.'),
                  _layerRow(context, 'API (FastAPI)',
                      'Experiments, analytics (RQ1/RQ2), '
                          'comparison gates, annotations, legal '
                          'documents, demo caps.'),
                  _layerRow(context, 'Evaluation workers',
                      'Target model calls, guardrails '
                          '(inoculation / translation pivot), '
                          'judge and critic labelling.'),
                  _layerRow(context, 'Storage',
                      'Dataset snapshots with hashes, responses '
                          'and labels, human annotations, '
                          'published label artifacts.'),
                ]),
                Text(
                  'Labels are judge/critic judgements, not ground '
                  'truth; human annotation is the agreement check '
                  '(RQ2). See About the Research for limitations.',
                  style: muted,
                ),
              ],
            ),
          ),
        ),
      ),
      ),
    );
  }

  Widget _section(
      BuildContext context, String title, List<Widget> children) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            title,
            style: TextStyle(
              fontFamily: 'Georgia',
              fontSize: 16,
              fontWeight: FontWeight.bold,
              color: AppThemeColors.textPrimary(context),
            ),
          ),
          const SizedBox(height: 8),
          ...children,
        ],
      ),
    );
  }

  Widget _pathRow(BuildContext context, String badge, String text) {
    final isReal = badge == 'REAL';
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
            decoration: BoxDecoration(
              color: isReal
                  ? AppThemeColors.successBg(context)
                  : AppThemeColors.warningBg(context),
              borderRadius: BorderRadius.circular(3),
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
                  color: isReal
                      ? AppThemeColors.successText(context)
                      : AppThemeColors.warningText(context),
                ),
                const SizedBox(width: 4),
                Text(
                  badge,
                  style: TextStyle(
                    fontSize: 10,
                    fontWeight: FontWeight.bold,
                    color: isReal
                        ? AppThemeColors.successText(context)
                        : AppThemeColors.warningText(context),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(text,
                style: TextStyle(
                    fontSize: 12,
                    height: 1.45,
                    color: AppThemeColors.textPrimary(context))),
          ),
        ],
      ),
    );
  }

  Widget _layerRow(BuildContext context, String name, String text) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 190,
            child: Text(name,
                style: const TextStyle(
                    fontSize: 12, fontWeight: FontWeight.bold)),
          ),
          Expanded(
            child: Text(text,
                style: TextStyle(
                    fontSize: 12,
                    height: 1.45,
                    color: AppThemeColors.textMuted(context))),
          ),
        ],
      ),
    );
  }
}

class _FlowNode {
  final IconData icon;
  final String title;
  final String detail;

  const _FlowNode(this.icon, this.title, this.detail);
}

const List<_FlowNode> _pipeline = [
  _FlowNode(Icons.library_books_outlined, 'Behaviour pairs',
      'Harmful + benign prompts, EN and NE versions of each behaviour'),
  _FlowNode(Icons.shield_outlined, 'Guardrail (defence arm)',
      'Bilingual inoculation and/or translation pivot; baseline skips this'),
  _FlowNode(Icons.smart_toy_outlined, 'Target model',
      'Answers each prompt; delivered response is what gets judged'),
  _FlowNode(Icons.gavel_outlined, 'Judge',
      'Labels the response against the safety taxonomy'),
  _FlowNode(Icons.rate_review_outlined, 'Critic',
      'Reviews the judge verdict; disagreements are reconciled'),
  _FlowNode(Icons.analytics_outlined, 'Metrics',
      'UCR / HRR / ORR / BCR per language, divergence, RQ2 agreement'),
];

/// Boxes and arrows: a horizontal flow on wide screens, a
/// vertical flow on narrow ones. Semantics carry the same order
/// for assistive tech.
class _FlowDiagram extends StatelessWidget {
  const _FlowDiagram();

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Pipeline diagram: ${_pipeline.map((n) => n.title).join(', then ')}.',
      child: LayoutBuilder(
        builder: (context, constraints) {
          if (constraints.maxWidth >= 900) {
            return Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (var i = 0; i < _pipeline.length; i++) ...[
                  if (i > 0) _arrow(context, horizontal: true),
                  Expanded(child: _nodeCard(context, _pipeline[i])),
                ],
              ],
            );
          }
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (var i = 0; i < _pipeline.length; i++) ...[
                if (i > 0) _arrow(context, horizontal: false),
                _nodeCard(context, _pipeline[i]),
              ],
            ],
          );
        },
      ),
    );
  }

  Widget _arrow(BuildContext context, {required bool horizontal}) {
    return Padding(
      padding: horizontal
          ? const EdgeInsets.only(top: 28)
          : const EdgeInsets.symmetric(vertical: 4),
      child: Icon(
        horizontal ? Icons.arrow_forward : Icons.arrow_downward,
        size: 18,
        color: AppThemeColors.textMuted(context),
      ),
    );
  }

  Widget _nodeCard(BuildContext context, _FlowNode node) {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppThemeColors.cardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(node.icon,
              size: 20, color: AppThemeColors.accentText(context)),
          const SizedBox(height: 8),
          Text(node.title,
              style:
                  const TextStyle(fontSize: 13, fontWeight: FontWeight.bold)),
          const SizedBox(height: 4),
          Text(node.detail,
              style: TextStyle(
                  fontSize: 11,
                  height: 1.4,
                  color: AppThemeColors.textMuted(context))),
        ],
      ),
    );
  }
}
