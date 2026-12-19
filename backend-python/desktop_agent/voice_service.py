"""Process entry point for Electron's optional local wake-word process."""
from .wake_word import WakeWordListener

if __name__ == '__main__':
    WakeWordListener(lambda: print('WAKE_WORD', flush=True)).start()
