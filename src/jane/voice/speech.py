from pathlib import Path
import numpy as np
import time
from scipy.io.wavfile import write
import sounddevice as sd

class Speeching:

    def __init__(self, config_audio, config_debug):
        self.rate = config_audio["sample_rate"]
        self.fs = config_audio["frame_size"]
        self.max_duration = config_audio["max_duration"]
        self.channels = config_audio["channels"]
        self.dtype = config_audio["dtype"]

        self.threshold = config_audio["start_threshold"]
        self.silence_duration = config_audio["silence_duration"]

        self.save_wav = config_debug["save_audio"]
        self.dir = config_debug["audio_dir"]

    def get_speech(self, path: Path):
        
        started_speaking = False
        silence_time = 0.0

        start_time = time.monotonic()
        recording = []

        print("Listening...")
        
        with sd.InputStream(samplerate= self.rate, channels= self.channels, dtype= "float32", blocksize= self.fs) as stream:
            while True:
                chunk, overflowed = stream.read(self.fs)

                recording.append(chunk.copy())

                current_time = time.monotonic()
                elapsed = current_time - start_time

                rms = np.sqrt(np.mean(chunk ** 2))
                
                print(f"RMS: {rms:.4f} | Threshold: {self.threshold}")

                if rms >= self.threshold:
                    if not started_speaking:
                        print("Speech detected")

                    started_speaking = True
                    silence_time = 0.0
            
                elif started_speaking:
                    silence_time += self.fs / self.rate
                    print(f"Silence: {silence_time:.2f}")

                if started_speaking and silence_time >= self.silence_duration:
                    print("Close recording")
                    break

                if elapsed >= self.max_duration:
                    print("Maximum duration reached")
                    break
            
            audio = np.concatenate(recording, axis=0).flatten()            

        if self.save_wav:

            path2save = Path(path / self.dir)
            path2save.mkdir(parents= True, exist_ok= True)
    
            file2save = Path(path2save / "output.wav")
            write(file2save, self.rate, audio)
            print("Finish writing") 
        
        return audio





