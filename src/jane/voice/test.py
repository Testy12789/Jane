import sounddevice as sd
import numpy as np

audio = sd.rec(
    int(5 * 44100),
    samplerate=44100,
    channels=1,
    dtype="float32",
    device=15
)

sd.wait()

print("RMS:", np.sqrt(np.mean(audio ** 2)))
print("Peak:", np.max(np.abs(audio)))
