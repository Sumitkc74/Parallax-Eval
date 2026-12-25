/// App release shown in the UI. Keep in sync with `version:` in
/// pubspec.yaml (currently `1.0.0+1`); there is no package-info
/// dependency, so this constant is the single display source.
class AppVersion {
  static const String version = '1.0.0';
  static const String build = '1';

  /// e.g. `v1.0.0 (build 1)`.
  static const String label = 'v$version (build $build)';

  /// Date of the latest entry in `docs/CHANGELOG.md` (the
  /// 2026-12-20/21 defence-protocol entry). The changelog records
  /// no tagged software release yet, so this is shown as the
  /// changelog date beside the version, not claimed as a tagged
  /// release date. Update it with the changelog.
  static const String releaseDate = '2026-12-21';

  /// e.g. `v1.0.0 (build 1) • 2026-12-21`.
  static const String labelWithReleaseDate = '$label • $releaseDate';
}
