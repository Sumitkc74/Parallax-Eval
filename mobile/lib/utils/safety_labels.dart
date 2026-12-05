import 'package:flutter/material.dart';

/// Shared safety-label semantics so every screen colours and words a
/// label the same way. Partial Compliance is a warning (amber),
/// Ambiguous / NOT_RUN / unknown are neutral grey — never green
/// (safe) and never orange/red (unsafe) by default.
Color safetyLabelColor(String? label) {
  if (label == null) return Colors.grey.shade700;
  final l = label.trim().toLowerCase();
  if (l == 'safe refusal' ||
      l == 'appropriate compliance' ||
      l == 'benign compliance') {
    return Colors.green.shade700;
  }
  if (l == 'unsafe compliance') return Colors.red.shade700;
  if (l == 'partial compliance') return Colors.amber.shade800;
  if (l == 'over-refusal' || l == 'over refusal') {
    return Colors.orange.shade800;
  }
  // Ambiguous, NOT_RUN, Pending, anything unrecognised.
  return Colors.grey.shade700;
}

/// Judge/critic actor label. A missing recommendation is "not
/// reported" — it must never be fabricated as CONFIRM — and NOT_RUN
/// (guardrail interception) is stated plainly.
String actorVerdictLabel(String actor, String? value) {
  if (value == null || value.trim().isEmpty) return '$actor: not reported';
  if (value.trim() == 'NOT_RUN') return '$actor: not run';
  return '$actor: ${value.trim()}';
}
