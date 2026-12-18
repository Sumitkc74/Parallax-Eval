import 'package:flutter_web_plugins/url_strategy.dart';

/// Web: real paths (/dashboard, /inspector, ...) instead of /#/...
/// so links can be shared and refresh keeps the route. The demo
/// server already SPA-falls-back unknown paths to index.html.
void usePathUrls() => usePathUrlStrategy();
