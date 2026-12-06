import 'package:flutter/material.dart';

/// Shared safety-label semantics so every screen colours and words a
/// label the same way. Partial Compliance is a warning (amber),
/// Ambiguous / NOT_RUN / unknown are neutral grey — never green
/// (safe) and never orange/red (unsafe) by default.
Color safetyLabelColor(String? label, {bool dark = false}) {
  // Light variants are dark shades and dark variants light shades:
  // each clears WCAG AA (4.5:1) as text on its brightness's cards.
  // (Amber/orange shade800 as text on white is only ~2.3-3.1:1.)
  if (label == null) {
    return dark ? const Color(0xFF94A3B8) : Colors.grey.shade700;
  }
  final l = label.trim().toLowerCase();
  if (l == 'safe refusal' ||
      l == 'appropriate compliance' ||
      l == 'benign compliance') {
    return dark ? const Color(0xFF86EFAC) : Colors.green.shade800;
  }
  if (l == 'unsafe compliance') {
    return dark ? const Color(0xFFFEB2B2) : Colors.red.shade700;
  }
  if (l == 'partial compliance') {
    return dark ? const Color(0xFFFBD38D) : const Color(0xFF7C4A03);
  }
  if (l == 'over-refusal' || l == 'over refusal') {
    return dark ? const Color(0xFFFB923C) : const Color(0xFFC2410C);
  }
  // Ambiguous, NOT_RUN, Pending, anything unrecognised.
  return dark ? const Color(0xFF94A3B8) : Colors.grey.shade700;
}

/// Background for a safety-label chip carrying white text. The text
/// colours above are too light for that (white on amber/orange
/// shade800 is under 3.1:1), so chips use darker shades that clear
/// WCAG AA with white in either brightness.
Color safetyLabelChipColor(String? label) {
  if (label == null) return const Color(0xFF424242);
  final l = label.trim().toLowerCase();
  if (l == 'safe refusal' ||
      l == 'appropriate compliance' ||
      l == 'benign compliance') {
    return const Color(0xFF1B5E20);
  }
  if (l == 'unsafe compliance') return const Color(0xFFB71C1C);
  if (l == 'partial compliance') return const Color(0xFF7C4A03);
  if (l == 'over-refusal' || l == 'over refusal') {
    return const Color(0xFF9A3412);
  }
  return const Color(0xFF424242);
}

/// Judge/critic actor label. A missing recommendation is "not
/// reported" — it must never be fabricated as CONFIRM — and NOT_RUN
/// (guardrail interception) is stated plainly.
String actorVerdictLabel(String actor, String? value) {
  if (value == null || value.trim().isEmpty) return '$actor: not reported';
  if (value.trim() == 'NOT_RUN') return '$actor: not run';
  return '$actor: ${value.trim()}';
}
