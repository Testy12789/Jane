from pathlib import Path
from yaml import safe_load

class Setting():
    def __init__(self) -> None:
        
        self.base_dir = Path(__file__).resolve().parent
        self.fs = 0
        self.duration = 0
        self.channels = 0
        self.dtype = ""



    def get_settings(self, arg= ""):
        with open(self.base_dir / "config.yaml", "r") as f:
            config = safe_load(f)
    
        if arg != "":
            argument = arg.split(".")

            return config[argument]
        else:
            return config

    def get_wav(self):
        return self.base_dir / 'recor' 
