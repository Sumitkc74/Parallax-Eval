/// App release shown in the UI. Keep in sync with `version:` in
/// pubspec.yaml (currently `1.0.0+1`); there is no package-info
/// dependency, so this constant is the single display source.
class AppVersion {
  static const String version = '1.0.0';
  static const String build = '1';

  /// e.g. `v1.0.0 (build 1)`.
  static const String label = 'v$version (build $build)';
}
