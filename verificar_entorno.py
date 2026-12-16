"""Comprueba instalación y configuración del TP6 sin consumir API."""

from importlib import import_module, metadata
from pathlib import Path
import sys
import tomllib


BASE_DIR = Path(__file__).resolve().parent
FEATURES = (
    ("langgraph.graph", ("StateGraph", "MessagesState")),
    ("langgraph.prebuilt", ("ToolNode", "tools_condition")),
    ("langgraph.checkpoint.sqlite.aio", ("AsyncSqliteSaver",)),
    ("langchain_core.tools", ("tool",)),
    ("langchain_openai", ("ChatOpenAI",)),
)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(f"Python: {sys.version.split()[0]}")
    if sys.version_info < (3, 12):
        print("Este TP requiere Python 3.12 o superior.")
        return 1

    proyecto = tomllib.loads((BASE_DIR / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    print(f"Proyecto: {proyecto['name']} {proyecto['version']}")
    faltantes = False
    for requisito in proyecto["dependencies"]:
        nombre, esperada = requisito.split("==", 1)
        try:
            instalada = metadata.version(nombre)
        except metadata.PackageNotFoundError:
            print(f"Falta instalar: {nombre}")
            faltantes = True
            continue
        if instalada != esperada:
            print(f"Versión diferente: {nombre}, instalada {instalada}, declarada {esperada}")
            faltantes = True
        else:
            print(f"Instalado: {nombre} {instalada}")
    if faltantes:
        print(r"Ejecutá .\.venv\Scripts\python.exe -m pip install -r requirements.txt")
        return 1

    for modulo, nombres in FEATURES:
        try:
            componente = import_module(modulo)
            if not all(hasattr(componente, nombre) for nombre in nombres):
                print(f"Faltan componentes requeridos en {modulo}.")
                return 1
        except ImportError:
            print(f"No se pudo cargar {modulo}.")
            return 1

    from pydantic import ValidationError
    from configuracion import load_settings

    try:
        config = load_settings()
    except ValidationError as error:
        campos = [".".join(map(str, e["loc"])) or "configuración" for e in error.errors(include_input=False)]
        print("Configuración inválida. Revisá: " + ", ".join(campos))
        return 1

    clave = config.api_key.get_secret_value()
    if not clave.startswith("sk-") or len(clave) < 25:
        print("Falta una clave OpenAI en el .env privado del TP6.")
        return 1
    print("\nClave OpenAI: presente; su valor no se muestra.")
    print(f"Modelo: {config.model}")
    print(f"Ruta SQLite configurada: {config.checkpoint_path}")
    print(f"Máximo de rondas del supervisor: {config.max_supervisor_rounds}")
    print(f"Máximo de refinamientos por especialista: {config.max_refinements_per_agent}")
    print(f"Límite de pasos del grafo: {config.recursion_limit}")
    print(f"Presupuesto de contexto por especialista: {config.max_specialist_context_chars} caracteres")
    print("\nEntorno listo para ejecutar el orquestador TP6.")
    print("El grafo aplica los límites de rondas, revisiones, pasos y contexto.")
    print("Comprobación local: no verifica vigencia ni saldo y no consume API.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
