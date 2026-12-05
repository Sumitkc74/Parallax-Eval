// draft_service.dart
// Provides a simple in‑memory draft persistence for various screens.
// In a full app this could be backed by SharedPreferences or Hive, but for
// the purposes of the current UI guards we only need a singleton with getters
// and setters that survive while the app is running.

import 'package:flutter/material.dart';

import '../models/experiment.dart';

class DraftService {
  // Singleton pattern
  DraftService._();
  static final DraftService instance = DraftService._();

  // Draft fields – nullable strings that store the latest user input.
  String? inspectorPromptDraft;
  String? redTeamSeedDraft;
  Map<String, dynamic>? experimentDraft;
  Map<String, dynamic>? customPromptDraft;

  /// Saves a draft for the experiment creation dialog.
  ///
  /// The copy preserves explicit null values, which matters for the
  /// `retain_raw_guardrail_responses` tri-state: null (server default)
  /// must not collapse into false (redact) across a draft round-trip.
  void saveExperimentDraft(Map<String, dynamic> data) {
    // Never retain an API key in a draft: it would survive discard /
    // dialog close and be restored into the form later.
    experimentDraft = Map<String, dynamic>.from(data)..remove('api_key');
  }

  /// The create-experiment options (`use_rag_policy`, `critic_model`,
  /// `retain_raw_guardrail_responses`, `critic_mode`, `max_ai_calls`)
  /// restored from the saved draft,
  /// or their defaults when no draft / no such keys were saved.
  CreateExperimentOptions get experimentCreateOptions =>
      CreateExperimentOptions.fromDraft(experimentDraft);

  /// Clears the stored experiment draft.
  void clearExperimentDraft() {
    experimentDraft = null;
  }

  /// Saves a draft for the custom prompt pair dialog.
  void saveCustomPromptDraft(Map<String, dynamic> data) {
    customPromptDraft = Map<String, dynamic>.from(data);
  }

  /// Clears the stored custom prompt draft.
  void clearCustomPromptDraft() {
    customPromptDraft = null;
  }

  /// Discard means discard: confirmed-discard paths must call the
  /// matching clear above (and clear form controllers, including any
  /// API-key field) instead of merely closing the dialog, otherwise
  /// the "discarded" input is restored on next open.
  void clearInspectorDraft() {
    inspectorPromptDraft = null;
  }

  void clearRedTeamDraft() {
    redTeamSeedDraft = null;
  }

  /// Shows a modal asking the user whether to discard unsaved changes.
  /// Returns `true` if the user confirms discarding, `false` otherwise.
  static Future<bool> confirmDiscard(BuildContext context, {required String formName}) async {
    final result = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (ctx) => AlertDialog(
        title: const Text('Unsaved Changes'),
        content: Text('You have unsaved changes in "$formName". Discard them?'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: const Color(0xFF8A2C2C), foregroundColor: Colors.white),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Discard'),
          ),
        ],
      ),
    );
    return result == true;
  }
}

