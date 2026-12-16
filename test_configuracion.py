"""Contratos de configuración y protección del secreto; sin leer claves reales."""

import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from configuracion import BASE_DIR, Settings, load_settings


class TestConfiguracion(unittest.TestCase):
    def test_el_secreto_no_aparece_en_representaciones_ni_diccionarios(self):
        config = Settings(api_key="MARCADOR_PRIVADO")
        self.assertNotIn("MARCADOR_PRIVADO", repr(config))
        self.assertNotIn("MARCADOR_PRIVADO", config.model_dump_json())
        self.assertNotIn("api_key", config.model_dump())

    def test_se_lee_solo_la_configuracion_del_tp6(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "NO_USAR", "MAX_SUPERVISOR_ROUNDS": "999"}):
            with patch("configuracion.dotenv_values", return_value={
                "OPENAI_API_KEY": "MARCADOR_LOCAL", "MAX_SUPERVISOR_ROUNDS": "4",
            }) as lectura:
                config = load_settings()
        lectura.assert_called_once_with(BASE_DIR / ".env", interpolate=False)
        self.assertEqual(config.api_key.get_secret_value(), "MARCADOR_LOCAL")
        self.assertEqual(config.max_supervisor_rounds, 4)

    def test_ruta_relativa_y_rechazo_de_destinos_incorrectos(self):
        config = Settings(checkpoints_db="data/ejemplo.sqlite")
        self.assertEqual(config.checkpoint_path, BASE_DIR / "data" / "ejemplo.sqlite")
        for ruta in ("../otro.db", ".env"):
            with self.subTest(ruta=ruta):
                with self.assertRaises(ValidationError):
                    Settings(checkpoints_db=ruta)

    def test_limites_invalidos_se_rechazan(self):
        for cambios in (
            {"max_supervisor_rounds": 0}, {"max_refinements_per_agent": -1},
            {"recursion_limit": 0}, {"max_specialist_context_chars": 999999},
        ):
            with self.subTest(cambios=cambios):
                with self.assertRaises(ValidationError):
                    Settings(**cambios)


if __name__ == "__main__":
    unittest.main()
