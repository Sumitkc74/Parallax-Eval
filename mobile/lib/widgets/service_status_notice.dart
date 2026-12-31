import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

/// Prominent notice shown when the live backend does not respond
/// (for example while the hosted API is suspended or waking).
///
/// Deliberately driven only by the observed error state, never by
/// a hardcoded host or return date: a baked-in "back on <date>"
/// line goes stale the moment the outage moves, while this notice
/// appears exactly when a load fails and clears on the next
/// successful load. It states what still works without the
/// backend — the published benchmark (bundled asset) and the
/// offline mock demo (client-side) — so a visitor is never left
/// at a dead end.
class ServiceStatusNotice extends StatelessWidget {
  const ServiceStatusNotice({
    Key? key,
    this.headline = 'Backend connection: unavailable',
    this.message = 'Live runs and saved experiments cannot load '
        'right now. The published benchmark results still work, '
        'and the offline mock demo runs entirely in your browser '
        '— no backend needed. This notice clears automatically '
        'when the backend responds again.',
    this.detail,
    this.onOpenOfflineMock,
    this.onOpenPublished,
    this.onRetry,
  }) : super(key: key);

  final String headline;
  final String message;

  /// Optional page-specific line folded into this one notice
  /// (the observed error, or that the list below is a saved
  /// copy from a stated time) so pages do not stack a second
  /// outage card under it saying the same thing.
  final String? detail;
  final VoidCallback? onOpenOfflineMock;
  final VoidCallback? onOpenPublished;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      container: true,
      liveRegion: true,
      label: '$headline. $message'
          '${detail == null ? '' : ' $detail'}',
      child: Container(
        key: const ValueKey('service-status-notice'),
        width: double.infinity,
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: AppThemeColors.warningBg(context),
          borderRadius: BorderRadius.circular(6),
          border: Border.all(
            color: AppThemeColors.warningBorder(context),
            width: 1.5,
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                ExcludeSemantics(
                  child: Icon(
                    Icons.cloud_off_outlined,
                    size: 22,
                    color: AppThemeColors.warningText(context),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    headline,
                    style: TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.w800,
                      color: AppThemeColors.warningText(context),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              message,
              style: TextStyle(
                fontSize: 13,
                height: 1.45,
                color: AppThemeColors.warningText(context),
              ),
            ),
            if (detail != null) ...[
              const SizedBox(height: 6),
              Text(
                detail!,
                key: const ValueKey('service-status-notice-detail'),
                style: TextStyle(
                  fontSize: 12,
                  height: 1.45,
                  color: AppThemeColors.warningText(context),
                ),
              ),
            ],
            if (onOpenOfflineMock != null ||
                onOpenPublished != null ||
                onRetry != null) ...[
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  if (onOpenOfflineMock != null)
                    ElevatedButton.icon(
                      key: const ValueKey('notice-open-offline-mock'),
                      onPressed: onOpenOfflineMock,
                      icon: const Icon(Icons.science_outlined, size: 16),
                      label: const Text('Open offline mock demo'),
                    ),
                  if (onOpenPublished != null)
                    OutlinedButton.icon(
                      key: const ValueKey('notice-open-published'),
                      onPressed: onOpenPublished,
                      icon: const Icon(Icons.explore_outlined, size: 16),
                      label: const Text('Published results'),
                    ),
                  if (onRetry != null)
                    TextButton.icon(
                      key: const ValueKey('notice-retry-backend'),
                      onPressed: onRetry,
                      icon: const Icon(Icons.refresh, size: 16),
                      label: const Text('Retry backend'),
                    ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}
