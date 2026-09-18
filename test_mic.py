import speech_recognition as sr
import time

recognizer = sr.Recognizer()
recognizer.energy_threshold = 400
recognizer.dynamic_energy_threshold = True

print("Listening...")
try:
    with sr.Microphone() as source:
        recognizer.adjust_for_ambient_noise(source, duration=0.5)
        print("Say something!")
        audio = recognizer.listen(source, timeout=3, phrase_time_limit=3)
        print("Recognizing...")
        text = recognizer.recognize_google(audio, language="en-IN").lower()
        print(f"You said: {text}")
except sr.WaitTimeoutError:
    print("Timeout")
except Exception as e:
    print(f"Error: {e}")
