"""Tests unitarios del parser de secciones de registra_envia_respuesta_09.py."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

RAIZ_V2 = Path(__file__).resolve().parent.parent
if str(RAIZ_V2) not in sys.path:
    sys.path.insert(0, str(RAIZ_V2))

import registra_envia_respuesta_09 as r  # noqa: E402


RESPUESTA_REAL = """## Escenario alcista

Texto del escenario alcista con suficiente contenido para la prueba.

## Escenario bajista

Texto del escenario bajista con suficiente contenido para la prueba.

## Conclusión

Confirmación y Selección interna del escenario predominante: alcista.
"""


RESPUESTA_LEGACY_CON_CODIGO = """```python
import matplotlib.pyplot as plt
plt.plot([1, 2, 3])
plt.savefig('chart.png')
```

```text
Saved chart.png
```

## Escenario alcista

Texto del escenario alcista con suficiente contenido para la prueba.

### Continuación y condiciones de invalidación

Confirmación alcista y condiciones de invalidación alcista.

## Escenario bajista

Texto del escenario bajista con suficiente contenido para la prueba.

### Continuación y condiciones de invalidación

Confirmación bajista y condiciones de invalidación bajista.

---

> **Selección interna del escenario predominante:** Escenario alcista.
"""


VARIANTES_ENCABEZADOS = """## 🚀 ESCENARIO ALCISTA

Cuerpo alcista.

## 📉 escenario bajista

Cuerpo bajista.

## 📌 CONCLUSIÓN

Cuerpo de conclusión final.
"""


VARIANTES_LEGACY = """## 🚀 ESCENARIO ALCISTA

Cuerpo alcista.

## 📉 escenario bajista

Cuerpo bajista.

### Continuacion e invalidacion

Cuerpo de continuación e invalidación.
"""


SIN_ENCABEZADOS = """Análisis narrativo sin encabezados markdown, explicando el mercado
con suficiente detalle para el respaldo.

```python
import matplotlib.pyplot as plt
plt.plot([3, 2, 1])
```

```text
salida de consola simulada
```

Más narrativa final que también debe conservarse.
"""


ENCABEZADOS_EN_CODIGO = """Análisis breve con bloques de código.

```python
# ## Escenario alcista
print("## Escenario bajista")
```
"""


SOLO_CODIGO = """```python
print("sin narrativa")
```
"""


ESTRUCTURA_PARCIAL = """## Escenario alcista

Solo hay sección alcista en esta respuesta.
"""


class TestParserRespuesta(unittest.TestCase):
    def test_formato_real_actual(self) -> None:
        datos = r.parsear_secciones(RESPUESTA_REAL)
        self.assertEqual(datos["modo"], "estructurado")
        self.assertTrue(datos["alcista"])
        self.assertTrue(datos["bajista"])
        self.assertTrue(datos["conclusion"])
        self.assertEqual(datos["faltantes"], [])
        self.assertNotIn("codigo", datos)
        self.assertIn("Texto del escenario alcista", str(datos["alcista"]))
        self.assertIn("Texto del escenario bajista", str(datos["bajista"]))
        self.assertIn("Confirmación", str(datos["conclusion"]))
        self.assertIn("Selección interna", str(datos["conclusion"]))

    def test_legacy_sin_codigo_requerido(self) -> None:
        datos = r.parsear_secciones(RESPUESTA_LEGACY_CON_CODIGO)
        self.assertEqual(datos["modo"], "estructurado")
        self.assertEqual(datos["faltantes"], [])
        self.assertNotIn("codigo", datos)
        self.assertNotIn("plt.plot", str(datos))
        self.assertIn("Confirmación alcista", str(datos["conclusion"]))
        self.assertIn("Confirmación bajista", str(datos["conclusion"]))
        self.assertIn("Selección interna", str(datos["conclusion"]))

    def test_variantes_encabezados(self) -> None:
        datos = r.parsear_secciones(VARIANTES_ENCABEZADOS)
        self.assertEqual(datos["modo"], "estructurado")
        self.assertIn("Cuerpo alcista", str(datos["alcista"]))
        self.assertIn("Cuerpo bajista", str(datos["bajista"]))
        self.assertIn("Cuerpo de conclusión", str(datos["conclusion"]))

    def test_variantes_legacy_conclusion(self) -> None:
        datos = r.parsear_secciones(VARIANTES_LEGACY)
        self.assertEqual(datos["modo"], "estructurado")
        self.assertIn("Cuerpo de continuación", str(datos["conclusion"]))

    def test_sin_encabezados_usa_fallback_narrativa(self) -> None:
        datos = r.parsear_secciones(SIN_ENCABEZADOS)
        self.assertEqual(datos["modo"], "narrativa_completa")
        narrativa = str(datos["narrativa"])
        self.assertIn("Análisis narrativo sin encabezados", narrativa)
        self.assertIn("Más narrativa final", narrativa)
        self.assertNotIn("matplotlib", narrativa)
        self.assertNotIn("salida de consola", narrativa)
        self.assertNotIn("plt.plot", str(datos))
        self.assertEqual(datos["faltantes"], [])

    def test_encabezados_dentro_de_codigo_no_se_parsean(self) -> None:
        datos = r.parsear_secciones(ENCABEZADOS_EN_CODIGO)
        self.assertEqual(datos["modo"], "narrativa_completa")
        self.assertEqual(datos["alcista"], "")
        self.assertEqual(datos["bajista"], "")
        self.assertIn("Análisis breve", str(datos["narrativa"]))

    def test_solo_codigo_sin_narrativa(self) -> None:
        datos = r.parsear_secciones(SOLO_CODIGO)
        self.assertEqual(datos["modo"], "narrativa_completa")
        self.assertEqual(datos["narrativa"], "")
        self.assertIn("narrativa", datos["faltantes"])

    def test_estructura_parcial(self) -> None:
        datos = r.parsear_secciones(ESTRUCTURA_PARCIAL)
        self.assertEqual(datos["modo"], "estructurado")
        self.assertTrue(datos["alcista"])
        self.assertEqual(datos["bajista"], "")
        self.assertEqual(datos["conclusion"], "")
        self.assertIn("bajista", datos["faltantes"])
        self.assertIn("conclusion", datos["faltantes"])
        self.assertNotIn("codigo", datos["faltantes"])

    def test_bitacora_solo_texto_y_timestamp(self) -> None:
        datos = r.parsear_secciones(RESPUESTA_REAL)
        timestamp = "2026-12-22T11:00:00-06:00"
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "bitacora.md"
            r.escribir_bitacora(
                ruta,
                RESPUESTA_REAL,
                Path("snapshot_2026_0000_5.csv"),
                datos,
                r._hash_texto(RESPUESTA_REAL),
                timestamp,
            )
            contenido = ruta.read_text(encoding="utf-8")
        self.assertIn(f"- timestamp: {timestamp}", contenido)
        self.assertIn(f"## {timestamp} — snapshot_2026_0000_5.csv", contenido)
        self.assertIn("Texto del escenario alcista", contenido)
        self.assertIn("Selección interna del escenario predominante", contenido)
        self.assertNotIn("matplotlib", contenido)
        self.assertNotIn("plt.plot", contenido)
        self.assertNotIn("Saved chart.png", contenido)


if __name__ == "__main__":
    unittest.main()
