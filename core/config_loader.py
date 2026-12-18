import pathlib
import json

def load_config():
    # The current folder: the visitor's workspace in the app, the project folder otherwise
    config_path = pathlib.Path.cwd() / "config.json"
    config = {}
    if config_path.exists():
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = json.load(f)
        except Exception as e:
            print(f"⚠️ Warning: Could not load config.json: {e}. Using default values.")
    return config
