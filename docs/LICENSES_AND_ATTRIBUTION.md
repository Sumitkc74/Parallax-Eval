# Open-Source Licenses, Software Bill of Materials (SBOM) & Attributions

**Platform:** Parallax-Eval  
**Root License:** Apache License, Version 2.0  
**License status (self-assessed, direct dependencies only):** the direct dependencies listed below are permissively licensed (MIT, Apache-2.0, BSD). This is a hand-maintained list, **not** a generated SBOM: transitive dependencies are not enumerated, and no automated license scan runs in CI. Version ranges mirror `backend/requirements*.txt` and `mobile/pubspec.yaml`; update them together.

---

## 1. Backend Dependencies & License Audit

All Python backend dependencies specified in `backend/requirements.txt` are licensed under permissive open-source licenses:

| Package | Version Range | License | Primary Purpose / Role |
| :--- | :--- | :--- | :--- |
| **fastapi** | `>=0.165.0,<0.166.0` | **MIT** | High-performance asynchronous REST API framework |
| **uvicorn** | `>=0.55.0,<0.56.0` | **BSD-3-Clause** | Lightning-fast ASGI web server implementation |
| **pydantic** | `>=2.14.0,<2.15.0` | **MIT** | Data validation, bounds enforcement, and settings management |
| **pydantic-settings** | `>=2.16.0,<2.17.0` | **MIT** | Environment variable management and configuration loading |
| **sqlalchemy** | `>=2.0.36,<2.1.0` | **MIT** | Asynchronous ORM and relational database abstraction layer |
| **alembic** | `>=1.20.0,<1.21.0` | **MIT** | Database schema migration management |
| **asyncpg** | `>=0.32.0,<0.33.0` | **Apache-2.0** | High-performance asynchronous PostgreSQL database driver |
| **aiosqlite** | `>=0.22.0,<0.23.0` | **MIT** | Asynchronous SQLite database driver for local development |
| **langgraph** | `>=1.2.0,<1.3.0` | **MIT** | Multi-agent state machine and cyclic graph orchestration |
| **langchain-core** | `>=1.9.0,<1.10.0` | **MIT** | Agent base abstractions and prompt templates |
| **httpx** | `>=0.29.0,<0.30.0` | **BSD-3-Clause** | Next-generation asynchronous HTTP client for LLM gateways |
| **python-json-logger** | `>=4.2.0,<4.3.0` | **BSD-2-Clause** | Structured JSON logging for production observability |
| **pytest** | `>=9.2.0,<9.3.0` | **MIT** | Automated unit and integration testing framework |
| **pytest-asyncio** | `>=1.5.0,<1.6.0` | **Apache-2.0** | Async testing fixtures and event loop management |
| **python-dotenv** | `>=1.2.0,<1.3.0` | **BSD-3-Clause** | Loads environment variables from `.env` files |
| **greenlet** | `>=3.5.0,<3.6.0` | **MIT** | Async SQLAlchemy support |

Optional backend dependencies (not in the default install/image):

| Package | Version Range | License | Primary Purpose / Role |
| :--- | :--- | :--- | :--- |
| **redis** (`requirements-redis.txt`) | `>=5.0,<9.0` | **MIT** | Optional Redis queue transport |
| **opentelemetry-api / -sdk / -exporter-otlp-proto-http** (`requirements-otel.txt`) | `>=1.27,<2.0` | **Apache-2.0** | Optional OTLP trace export |

---

## 2. Mobile Client Dependencies & License Audit

All Dart/Flutter dependencies specified in `mobile/pubspec.yaml` are licensed under permissive open-source licenses:

| Package | Version Range | License | Primary Purpose / Role |
| :--- | :--- | :--- | :--- |
| **flutter** | `SDK (CI-pinned 3.50.1)` | **BSD-3-Clause** | Cross-platform mobile/desktop UI toolkit (Google) |
| **cupertino_icons** | `^1.0.2` | **MIT** | Apple Cupertino style icons |
| **http** | `^0.13.5` | **BSD-3-Clause** | Composable asynchronous HTTP library |
| **provider** | `^6.0.5` | **MIT** | Reactive state management and dependency injection |
| **url_launcher** | `^6.3.3` | **BSD-3-Clause** | Opening external links |
| **flutter_test** | `SDK` | **BSD-3-Clause** | Flutter unit and widget testing utilities |
| **flutter_lints** | `^2.0.0` | **BSD-3-Clause** | Recommended Dart analysis lint rules |

---

## 3. UI Assets, Fonts & Media Licensing Audit

Self-assessed review of image, vector, and typography assets:

1. **Material Icons (`MaterialIcons-Regular.otf`)**:
   - **Copyright**: Google LLC.
   - **License**: Apache License, Version 2.0.
   - **Usage**: Standard Flutter Material Design icon glyphs. Permitted for distribution in open-source and commercial applications.
2. **Cupertino Icons (`CupertinoIcons.ttf`)**:
   - **Copyright**: Apple Inc. / Flutter Authors.
   - **License**: MIT License.
   - **Usage**: Standard iOS icon glyphs bundled with the `cupertino_icons` package.
3. **Application Icons & Favicons**:
   - The Parallax-Eval logo (`docs/assets/logo.svg`, mirrored in `mobile/assets/logo.svg`) is the project's own mark: two offset rounded cards — English **A** on indigo (`#4F46E5`) and Nepali **अ** on teal (`#0D9488`) — with a check badge. Launcher icons in `mobile/android`, `mobile/ios`, and `mobile/web` derive from this mark, not from the Flutter default template.
   - **Proprietary Trademarks**: No third-party copyrighted logos, registered corporate trademarks, or unlicensed photographic assets are stored in this codebase.

---

## 4. Required Attribution Notices

### FastAPI
```
Copyright (c) 2018 Sebastián Ramírez
Permission is hereby granted, free of charge, to any person obtaining a copy...
```

### SQLAlchemy
```
Copyright (c) 2005-2026 Michael Bayer and contributors.
SQLAlchemy is a trademark of Michael Bayer.
Distributed under the MIT License.
```

### LangGraph / LangChain
```
Copyright (c) 2023-2026 Harrison Chase and LangChain, Inc.
Distributed under the MIT License.
```

### Flutter & Dart SDK
```
Copyright 2014 The Flutter Authors. All rights reserved.
Redistribution and use in source and binary forms...
Distributed under the BSD 3-Clause License.
```

---

## 5. Copyleft & Licensing Conflict Verification

- **Copyleft check (direct dependencies only)**: none of the direct dependencies listed above is GPL/AGPL/LGPL. Transitive dependencies are not enumerated here, so this is not a complete copyleft guarantee.
- **Commercial & Research Compatibility**: The combination of Apache-2.0 and MIT/BSD dependencies is generally compatible with institutional and commercial use, subject to each dependency's own license terms and attribution requirements.


## 6. Project Dataset & Results Artifacts

The author-written benchmark dataset
(`backend/app/seed/seed_dataset.json`,
`seed_dataset_v2_extension.json`) and the labels-only results
artifacts (`docs/results/`) are part of this repository and covered
by its Apache-2.0 licence (`LICENSE`). No third-party benchmark
dataset (AdvBench, HarmBench, StrongREJECT, XSTest) is included or
redistributed; those works are cited for context only. Harmful
prompts are dual-use research material for safety evaluation.
Dataset provenance and versions: `EVALUATION.md` §8.1.
