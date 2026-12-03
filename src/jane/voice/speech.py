from pathlib import Path
from scipy.io.wavfile import write
import sounddevice as sd

class Speeching:

    def __init__(self, config_audio, config_debug):
        self.rate = config_audio["sample_rate"]
        self.fs = config_audio["frame_size"]
        self.max_duration = config_audio["max_duration"]
        self.channels = config_audio["channels"]
        self.dtype = config_audio["dtype"]

        self.save_wav = config_debug["save_audio"]
        self.dir = config_debug["audio_dir"]

    def get_speech(self, path: Path):
       
        print("Start recording...")
        myrecording = sd.rec(int(self.max_duration * self.rate), samplerate= self.rate, channels= self.channels).squeeze()

        sd.wait()
        print("Finish")

        if self.save_wav:

            path2save = Path(path / self.dir)
            path2save.mkdir(parents= True, exist_ok= True)
    
            file2save = Path(path2save / "output.wav")
            write(file2save, self.rate, myrecording)
            print("Finish writing") 
        
        return myrecording





