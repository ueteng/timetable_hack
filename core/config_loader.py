import pathlib
import json

def load_config():
    base_dir = pathlib.Path(__file__).parent.parent
    config_path = base_dir / "config.json"
    config = {}
    if config_path.exists():
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = json.load(f)
        except Exception as e:
            print(f"⚠️ Warning: Could not load config.json: {e}. Using default values.")
    return config
