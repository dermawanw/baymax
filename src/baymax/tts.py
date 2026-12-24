from pathlib import Path
import time
import sounddevice as sd
from pocket_tts import TTSModel

DEFAULT_VOICE = Path("data/voice_ref.wav")


class BaymaxTTS:
    def __init__(self, voice_path: Path = DEFAULT_VOICE) -> None:
        if not voice_path.exists():
            raise FileNotFoundError(f"Audio referensi tidak ditemukan: {voice_path}")
        self.model = TTSModel.load_model(temp=0.9)
        self.voice_state = self.model.get_state_for_audio_prompt(
            str(voice_path), truncate=True
        )
        self.sample_rate = self.model.sample_rate

    def speak(self, text: str) -> None:
        audio = self.model.generate_audio(self.voice_state, text)
        sd.play(audio.numpy(), samplerate=self.sample_rate)
        sd.wait()

if __name__ == "__main__":
    t0 = time.perf_counter()
    tts = BaymaxTTS()
    print(f"Load model + voice state: {time.perf_counter() - t0:.2f}s")

    t1 = time.perf_counter()
    tts.speak("Hello. I am Baymax, your personal healthcare companion.")
    print(f"Generate + play: {time.perf_counter() - t1:.2f}s")