# Declaración de uso de herramientas de inteligencia artificial

Este documento declara el uso de herramientas de inteligencia artificial (IA) en la elaboración de la documentación y el código de **ERP-MIGAL**, conforme a [CONTRIBUTING.md](../CONTRIBUTING.md), apartado 5. Distingue los usos comprobables en el historial del repositorio de los usos declarados por el equipo que no dejan evidencia en él.

La revisión y aprobación del contenido generado con apoyo de IA son responsabilidad del equipo. El uso de IA no convierte una propuesta en evidencia empresarial ni en una verificación técnica en Odoo.

## 1. Usos verificables en el repositorio

| Herramienta | Uso | Evidencia comprobable |
|---|---|---|
| OpenAI Codex | Elaboración de los cambios documentales de procesos y reglas, datos y trazabilidad, y casos de prueba. | Ramas `codex/b2-procesos-reglas`, `codex/b3-datos-trazabilidad` y `codex/b4-casos-prueba`, integradas mediante los PR #8, #9 y #10. |
| GitHub Copilot (revisor de PR) | Revisión automática de los Pull Requests. | Revisiones de `copilot-pull-request-reviewer[bot]` en los PR #5 al #19. |
| Herramientas LLM (ChatGPT / Claude) | Asistencia en la programación en Python, depuración de errores y generación de datos sintéticos (JSON) para el entorno de pruebas del Agente Comercial O2C. | Commits de implementación del agente comercial integrados en el PR #19. |
| Claude Code (Anthropic) | Evaluación del repositorio y planificación del agente de cuentas por pagar; programación de las herramientas `cruzar_factura`, `facturas_por_revisar` y `proponer_programa_pagos` y de los botones del asistente, y de la importación y comparación de la factura electrónica del proveedor, de las escuchas de recepción e inconsistencia contable y de la preparación de facturas en borrador y de la comparación con el total del comprobante, sus pruebas y la actualización de la ficha del agente; ejecución de las pruebas y revisión del asistente en el navegador en un entorno local aislado con datos sintéticos. | Commits de la rama `feat/agente-pagos`. |
| ChatGPT (OpenAI) | Apoyo en la elaboración y corrección del addon de reportes y las personalizaciones comerciales de Odoo 19. | Cambios en `migal_reportes` y `partner_relation_multi`. Validación estática durante la publicación. |
| Google AI Pro (Gemini CLI / Jules) y Antigravity | Asistencia en el diseño, implementación, pruebas unitarias, documentación y actualización sobre `main` del Agente de Cuentas por Cobrar (`migal_agente_cobranzas`): lista priorizada de cobranza, borrador individual de recordatorio WhatsApp, listeners de eventos `EV-018` y `EV-058` y compatibilidad de `EV-018` con `migal_finanzas`. | Cambios en `custom_addons/migal_agente_cobranzas/` y `producto/agentes/cobranzas.md` preparados en la rama `feat/agente-cobranzas` (responsable: Gabriel Martínez), sujetos a revisión de Diego, aprobación de Luis y ejecución de pruebas en Odoo. |

Los PRs registran además una aprobación humana antes de su integración en la rama principal.

## 2. Usos declarados sin evidencia en el repositorio

Las siguientes herramientas se utilizaron fuera del repositorio. Sus salidas no se incorporaron directamente mediante commits de la herramienta, por lo que el equipo declara su alcance.

| Herramienta | Uso declarado | Estado |
|---|---|---|
| Claude (Anthropic) | Búsqueda de información de referencia, estructuración de la arquitectura documental, análisis de alineamiento entre ramas y apoyo en la lógica de creación del agente comercial. | Declarado por el equipo de desarrollo. |
| ChatGPT (OpenAI) | Ordenamiento de ideas, refinamiento de la redacción técnica, validación de reglas de negocio y apoyo en la definición de los prompts del agente. | Declarado por el equipo de desarrollo. |
| Gemini (Google) | Revisión, reestructuración y análisis de las variables de la cadena de suministro, catálogo de activos, plan de mantenimiento y continuidad operativa para los entregables de la PC3. | Declarado por el equipo (Alejandro Flores, César Joaquín, Diego Pinedo). |

## 3. Uso en la elaboración de los primeros Pull Requests (PR #1 a #7)

Durante la elaboración y estructuración inicial del proyecto (PR #1 al #7), el equipo utilizó herramientas de IA (principalmente ChatGPT y Claude) como apoyo general para buscar información sobre estándares de arquitectura empresarial, ordenar las ideas iniciales, estructurar las tablas de decisiones (ADRs) y realizar correcciones ortográficas y de estilo. 

Todos los resultados generados fueron analizados, adaptados a la realidad operativa de la ferretería MIGAL y validados manualmente por los integrantes del equipo antes de su integración al repositorio.

## 4. Criterios aplicados y limitaciones

- Los hechos sobre MIGAL proceden de las fuentes registradas en [fuentes del negocio](fuentes-negocio.md), no de las herramientas de IA.
- Las herramientas de IA no ejecutaron pruebas en la instancia local de Odoo, salvo Claude Code en el agente de cuentas por pagar, que las ejecuta, y revisa las respuestas del chat en el navegador, en un entorno aislado con datos sintéticos, sin respaldo ni datos del negocio.
- Las salidas de IA se revisaron mediante Pull Requests antes de integrarse en `main`.
- Esta declaración se actualiza cuando se incorpora un nuevo uso relevante de IA.