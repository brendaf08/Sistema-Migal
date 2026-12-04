# Validación de la experiencia MIGAL · 2026-12-04

Base de código: `main` en `d68c8427d704aaecc7bfda8304aac43f061431d0` (PR #34). Odoo `19.0-20261123`, imagen local `migal-pc3-odoo`, PostgreSQL 16, Docker Desktop en macOS. Versiones: `migal_ui` 19.0.1.9.0 y `migal_finanzas` 19.0.1.2.0.

| Comprobación | Resultado observado |
|---|---|
| Instalación final desde cero, sin idioma ni plan contable preconfigurados y sin datos demo automáticos | 26 pruebas propias, 0 fallos, 0 errores. Las pruebas crean sus datos/permisos contables aislados. |
| Integración final: núcleo, seis especialistas, solicitudes, OCR, interfaz y finanzas; carga/actualización de reportes | 391 pruebas, 0 fallos, 0 errores. |
| Factura anterior de 1,000 con abono de 400 | Se conservan 600 pendientes; el abono aplicado no se convierte en otro anticipo. El test original del núcleo pasa. |
| Órdenes nuevas con cobros parciales/completos, cancelación, reversión y anticipos | Probadas; sin duplicación de deuda/pagos y con rechazo de anticipos ya aplicados. |
| Compras nuevas y cuentas por pagar anteriores | Probadas juntas; los pagos vinculados a una compra no se restan de nuevo como movimientos anteriores. |
| Base peruana con etiquetas anteriores | La traducción reemplaza «Facturación» por «Finanzas»; la instalación no exige `es_PE` activo. |
| Datos sintéticos opcionales | 4 escenarios de venta, 2 proveedores y 2 compras; venta sin stock de S/ 2,301 con 90% pagado y S/ 230.10 pendiente; mostrador entregado y cobrado; ninguna factura interna. |
| Repetir carga sintética | No cambian los conteos de clientes, ventas, compras ni pagos. |
| Scripts de actualización | Bash pasa `bash -n`; las listas de módulos de Bash y PowerShell coinciden e incluyen ambos módulos nuevos. PowerShell no se ejecutó en Windows en esta validación. |
| Actualización local sobre la base existente | Registro de Odoo cargado correctamente; verificador operativo sin pendientes y HTTP de acceso 200. Respaldo privado previo de base y filestore. |
| Conservación de registros locales | Antes/después: 12 ventas, 3 compras, 5 pagos, 41 contactos y 14 usuarios. No se cargó la demo en esa base. |

La ejecución ampliada detectó dos pruebas antiguas de integración que ya no representaban `main`: Marketing esperaba suministro simulado después de su implementación real, y OCR no configuraba el consentimiento independiente. Se actualizaron esas pruebas; no se relajó la seguridad del código de OCR ni del orquestador. El resumen de Contabilidad conserva sus claves anteriores y sus valores sobre documentos internos, además de los nuevos indicadores operativos.

Los registros completos se guardaron de forma privada en el entorno de preparación. No se versionan respaldos, filestore, credenciales ni extractos de datos de clientes. La demostración solo permite bases con prefijos de prueba y requiere configuración contable explícita; no concede roles ni genera contraseñas.

Para configurar y desplegar: [EXPERIENCIA_MIGAL.md](EXPERIENCIA_MIGAL.md). Revisar las órdenes históricas parcialmente facturadas antes del cambio operativo; siguen el criterio contable anterior y no se migran automáticamente como un segundo cargo.
