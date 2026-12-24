"""Chrona desktop assistant. One Qt loop per Windows session."""
import json
import dialogue
import distribution
import windows_apps
import screen_capture
import os
from pathlib import Path
import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal, Qt, QUrl
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QMenu, QSystemTrayIcon, QMessageBox, QInputDialog,
                               QFileDialog)
from core import Turn, route, launch, find_music
from models import HOME, default_model
from overlay import Logo
from native import Native, primary, login, accessibility, unlocked
from channel import Link, local_answer
from audio import Audio
from speech_output import Speaker
from answer_view import open_chat, structured, thumbnails


def run(work,*args):
    threading.Thread(target=work,args=args,daemon=True).start()


def demo(logo,action=False):
    logo.enter('listening')
    QTimer.singleShot(2250,lambda: logo.enter('processing'))
    def done():
        if action:
            logo.enter('done')
        else:
            logo.answer('What’s a deadlock?', 'A deadlock happens when two or more processes are stuck waiting for resources held by one another.\n\nExample   A holds the printer and waits for the scanner. B holds the scanner and waits for the printer. Neither can continue.')
    QTimer.singleShot(4350,done)


class Assistant(QObject):
    event = Signal(str,object,object)

    def __init__(self, logo):
        super().__init__()
        self.logo = logo
        self.native = Native()
        if not self.native.isHidden():
            self.native.hide()
        self.native.pressed.connect(self.trigger)
        self.native.suspended.connect(self.suspend)
        self.file = HOME/'preferences.json'
        try:
            self.cfg = json.loads(self.file.read_text(encoding='utf8'))
        except (OSError,ValueError):
            self.cfg = {}
        if distribution.PRODUCTION:
            self.cfg['model']='small'
        self.armed = self.remote = self.locked = self.wake = False
        self.turn = self.player = self.dialog = None
        self.last = 0
        self.last_method = '—'
        self.detected = {'HEY_CHRONA':'untested','HEY_ATC':'untested'}
        self.pending_chat = self.mail = self.reply = None
        self.speaker = Speaker(self.event.emit)
        self.logo.reply.connect(self.respond)
        self.logo.card.voice.clicked.connect(self.toggle_voice)
        self.logo.card.voice.setText('Mute' if self.cfg.get('speak',True) else 'Unmute')
        self.input_box = None
        self.finished = False
        self.connection = 'Choose Pair browser in the tray'
        self.event.connect(self.handle, Qt.QueuedConnection)
        self.audio = Audio(self.event.emit)
        self.link = Link(self.event.emit)
        self.browser=self.recent=None
        self.apps=windows_apps.Catalog()
        run(self.apps.refresh)
        self.build_menu()
        self.link.status['version']=distribution.VERSION
        self.link.start()
        if distribution.PRODUCTION:
            run(self.check_update)
            self.updates=QTimer(self,interval=86400000)
            self.updates.timeout.connect(lambda:run(self.check_update))
            self.updates.start()
        self.watch = QTimer(self,interval=750)
        self.watch.timeout.connect(self.refresh)
        self.logo.card.dismissed.connect(self.cancel)
        self.watch.start()
        self.refresh()
        self.paint = QTimer(self,interval=95)
        self.paint.setSingleShot(True)
        self.paint.timeout.connect(lambda:self.display(False))

    def build_menu(self):
        pix = QPixmap.fromImage(self.logo.image).copy(108,38,311,307)
        self.tray = QSystemTrayIcon(QIcon(pix),self)
        menu = self.menu = QMenu()
        self.summary = menu.addAction('Chrona')
        self.summary.setEnabled(False)
        self.mic = menu.addAction('Microphone closed')
        self.mic.setEnabled(False)
        self.details = menu.addAction('Speech')
        self.details.setEnabled(False)
        menu.addAction('Pair browser', self.pair)
        if distribution.PRODUCTION:
            menu.addAction('Check for updates · '+distribution.VERSION,lambda:run(self.check_update,True))
        menu.addAction('Cancel / dismiss',self.cancel)
        menu.addAction('Preview overlay',self.preview)
        menu.addSeparator()

        def toggle(label,key,initial,callback):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(bool(initial))
            action.toggled.connect(callback)
            return action

        self.mute = toggle('Mute assistant','mute',self.cfg.get('mute'),lambda v:self.save('mute',v))
        self.consent = toggle('Allow local wake listening on this PC','allow',self.cfg.get('allow'),lambda v:self.save('allow',v))
        self.screen_setting=toggle('Allow screen analysis (Gemini)','screenConsent',False,self.allow_screen)
        self.page_setting=menu.addAction('Pair / disconnect full-page extension',self.pair_page)
        menu.addAction('Choose microphone',lambda:run(self.inputs))
        menu.addAction('Calibrate in a quiet room',self.calibrate)
        menu.addAction('Test both wake phrases (30 seconds)',self.test_wake)
        menu.addAction('Calibrate Hey Chrona with my voice',self.personalize)
        menu.addAction('Delete Hey Chrona calibration',self.forget_phrase)
        menu.addAction('Diagnostics',self.diagnostics)
        menu.addAction('Wake sensitivity',lambda:self.number('threshold','Detection threshold ×100 (lower is more sensitive)',18,5,80))
        menu.addAction('End silence',lambda:self.number('silenceMs','Milliseconds',1000,400,2400))
        menu.addAction('No-speech timeout',lambda:self.number('timeout','Seconds',5,2,15))
        menu.addAction('Maximum command length',lambda:self.number('maxSeconds','Seconds',25,6,60))
        menu.addAction('Shortcut',lambda:self.number('key','Ctrl + F number',3,1,12))
        if not distribution.PRODUCTION:
            menu.addAction('Speech model',lambda:self.choose('model','Installed multilingual model',['tiny','base','small'],default_model()))
        menu.addAction('Speech language',lambda:self.choose('language','Recognition language',['auto','hi','en'],'auto'))
        menu.addAction('Select local music folder',self.folder)
        menu.addAction('Stop local music',self.stop_music)
        self.provider = toggle('Offline Q&A only (Ollama)','offline',self.offline(),self.switch_mode)
        self.provider.setVisible(not distribution.PRODUCTION)
        try:
            toggle('Start at Windows sign-in','login',login(),self.startup)
        except OSError:
            pass
        menu.addSeparator()
        menu.addAction('Unpair this PC',self.revoke)
        menu.addAction('Quit',QApplication.quit)
        self.tray.setContextMenu(menu)
        self.tray.show()

    def check_update(self,manual=False):
        try:
            version=distribution.latest()
            if version or manual:
                self.event.emit('update',None,version)
        except Exception:
            if manual:
                self.event.emit('update',None,None)

    def info(self,text):
        self.tray.showMessage('Chrona ATC',text,QSystemTrayIcon.Information,6000)

    def screen_enabled(self):
        return bool(self.link.permission and self.cfg.get('screenConsent')==self.link.permission)

    def allow_screen(self,enabled):
        approved=False
        if enabled:
            if not self.armed or not self.link.permission or self.offline():
                self.info('Enable the paired online assistant before allowing screen analysis.')
            else:
                approved=QMessageBox.question(None,'Allow screen analysis?',
                    'Only on a screen analysis command, Chrona will send an image of the active window '
                    'through your paired server to Google Gemini. Images can include personal data. '
                    'Close sensitive content first. Chrona keeps no screenshot history. Follow-ups use '
                    'answer text in memory for five minutes. Full pages require separate browser permission. '
                    'You can turn this off here at any time.',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes
        if not approved:
            self.close_browser()
            self.recent=None
            if self.link.online:
                self.link.out.put(dict(type='forgetScreen'))
        self.save('screenConsent',self.link.permission if approved else None)
        self.sync_screen()

    def sync_screen(self):
        self.screen_setting.blockSignals(True)
        self.screen_setting.setChecked(self.screen_enabled())
        self.screen_setting.blockSignals(False)
        self.page_setting.setEnabled(self.screen_enabled() and self.armed and not self.offline())

    def close_browser(self):
        if self.browser:
            self.browser.close()
            self.browser=None

    def pair_page(self):
        if self.browser:
            self.close_browser()
            return self.info('Page extension disconnected.')
        if not self.screen_enabled() or not self.armed or self.offline():
            return
        from page_bridge import Browser
        try:
            self.browser=Browser()
        except OSError:
            return self.info('The local page extension port is busy.')
        box=QMessageBox(QMessageBox.Information,'Chrona full page',
            'Paste this session code into the Chrona full-page extension on a trusted page. '
            'Full-page voice requests can include offscreen content from that tab. '
            'Select this tray option again to disconnect.\n\n'+self.browser.key)
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.exec()

    def screen_request(self,turn,text,plan,follow):
        turn.screen=True
        hi=turn.language=='hinglish'
        self.title='Screen analysis'
        if self.offline() or not self.screen_enabled():
            msg=('Screen analysis ke liye online mode aur tray mein Allow screen analysis enable karo.'
                 if hi else 'In online mode, turn on Allow screen analysis in the Chrona tray menu first.')
            return self.handle('error',turn,msg)
        if not turn.scope or turn.scope!=self.link.scope:
            return self.handle('error',turn,'Active Chrona chat check karo.' if hi else 'Check the active Chrona chat.')
        if follow:
            return self.ask(text,screen={'scope':'follow'})
        # Exclusion is also applied to the card in case its native handle has changed.
        excluded=screen_capture.user.SetWindowDisplayAffinity(int(self.logo.winId()),0x11)
        screen_capture.user.SetWindowDisplayAffinity(int(self.logo.card.winId()),0x11)
        if not excluded:
            self.logo.hide()
            turn.restore=True
        run(self.read_window,turn,text,plan['full'],self.browser)

    def read_window(self,turn,text,full,browser):
        try:
            if not self.armed or not self.screen_enabled() or self.link.scope!=turn.scope:
                raise screen_capture.CaptureError('target')
            if getattr(turn,'restore',False):
                time.sleep(.04)
            packet=screen_capture.capture(turn.target,turn,full,browser)
            self.event.emit('frame',turn,(text,packet))
        except Exception as exc:
            reason=str(exc) if isinstance(exc,screen_capture.CaptureError) else 'target'
            self.event.emit('capture_failed',turn,reason)

    def recent_kind(self):
        if self.recent and self.recent[0]==self.link.scope and self.recent[1]>time.monotonic():
            return self.recent[2]
        return None

    def startup(self,value):
        try:
            login(value)
        except OSError:
            self.info('Windows did not allow changing sign-in startup.')

    def save(self,key,value):
        self.cfg[key] = value
        HOME.mkdir(parents=True,exist_ok=True)
        self.file.write_text(json.dumps(self.cfg),encoding='utf8')
        self.cancel()
        self.refresh()

    def number(self,key,title,default,low,high):
        factor = 100 if key=='threshold' else 1
        val,ok = QInputDialog.getInt(None,'Chrona',title,round(self.cfg.get(key,default/factor)*factor),low,high)
        if ok:
            self.save(key,val/factor if factor>1 else val)

    def choose(self,key,title,items,default):
        value = self.cfg.get(key) or default
        val,ok = QInputDialog.getItem(None,'Chrona',title,items,items.index(value) if value in items else 0,False)
        if ok:
            self.save(key,None if val=='auto' else val)

    def inputs(self):
        try:
            import sounddevice as sd
            names = {i:d['name'] for i,d in enumerate(sd.query_devices()) if d['max_input_channels']}
            self.event.emit('inputs',None,names)
        except Exception:
            self.event.emit('info',None,'No input devices available.')

    def calibrate(self):
        if not self.armed or self.turn:
            return self.info('Enable Chrona and finish the current turn first.')
        self.audio.calibrate = True
        self.audio.restart.set()

    def offline(self):
        return not distribution.PRODUCTION and self.cfg.get('offline', False)

    def switch_mode(self,value):
        if not value:
            self.cfg['cloud'] = True
        self.save('offline',value)

    def personalize(self):
        if not (self.armed and self.wake and self.cfg.get('allow')) or self.input_box:
            return self.info('Enable both wake permissions first.')
        from personal_wake import calibrator
        self.cancel()
        self.input_box=calibrator(self.cfg)
        self.refresh()
        try:
            self.input_box.exec()
        finally:
            self.input_box=None
            self.refresh()

    def forget_phrase(self):
        from personal_wake import PROFILE
        try:
            PROFILE.unlink(missing_ok=True)
            self.audio.restart.set()
            self.info('Personal wake calibration deleted.')
        except OSError:
            self.info('Could not delete the calibration. Check folder permissions.')

    def test_wake(self):
        if self.turn or not self.armed or not self.wake or not self.cfg.get('allow'):
            return self.info('Dismiss the current answer and enable both wake permissions first.')
        self.detected = dict.fromkeys(self.detected,'untested')
        self.audio.test_until = time.monotonic()+30
        self.audio.restart.set()
        self.info('Say Hey Chrona and Hey ATC separately. Commands are disabled in this local wake test.')
        QTimer.singleShot(30000,self.diagnostics)

    def diagnostics(self):
        if self.locked or not unlocked():
            return
        status = self.link.status
        engine = status.get('wakeStatus','Paused')
        QMessageBox.information(None,'Chrona diagnostics','\\n'.join([
            self.connection+' · '+status.get('state','Paused'), status.get('mic','Closed'),
            'Input level · '+status.get('level','—'),status.get('speech','Speech idle'),
            self.audio.notice.get('detectors','Starting')+' · '+engine, 'Hey Chrona · '+self.detected['HEY_CHRONA'],
            'Hey ATC · '+self.detected['HEY_ATC'],
            'Threshold '+str(self.cfg.get('threshold',.18))+' · no confidence score from engine',
            'Last activation · '+self.last_method,
            'Offline Q&A selected' if self.offline() else 'Chrona provider configured' if self.link.online and self.link.provider else 'Check backend or provider key']))

    def folder(self):
        path = QFileDialog.getExistingDirectory(None,'Choose a local music folder')
        if path and not path.startswith(('//','\\\\')):
            self.save('folder',path)

    def preview(self):
        self.cancel()
        self.logo.enter('listening')
        QTimer.singleShot(2200,lambda: self.logo.dismiss() if not self.turn else None)

    def pair(self):
        if self.link.online:
            self.info('Already paired. Unpair before changing the browser.')
        else:
            self.link.pair.set()
            self.info('Requesting a two-minute pairing code…')

    def revoke(self):
        if not self.link.online:
            return self.info('Offline. Unpair in browser Settings or reconnect.')
        self.save('allow',False)
        self.consent.setChecked(False)
        self.remote = False
        self.refresh()
        self.link.out.put(dict(type='revoke'))

    def suspend(self,value):
        self.locked = value
        if value:
            self.cancel()
            if self.dialog:
                self.dialog.reject()
        self.refresh()

    def refresh(self):
        allowed = (self.remote and self.link.online and time.monotonic()-self.last < 7 and
                   not self.locked and not self.cfg.get('mute') and unlocked())
        if not allowed and self.armed:
            self.cancel()
        self.armed = allowed
        self.sync_screen()
        if not allowed or not self.screen_enabled() or self.offline():
            self.close_browser()
            if not allowed:
                self.recent=None
        if self.turn and getattr(self.turn,'screen',False) and self.turn.scope!=self.link.scope:
            self.cancel()
        n = self.cfg.get('key',3)
        ok = self.native.shortcut(n if allowed and not self.input_box else None)
        shortcut = 'Ctrl+F'+str(n)
        if not ok:
            shortcut += ' busy · choose another in tray'
        active = self.wake and bool(self.cfg.get('allow'))
        self.audio.configure(allowed and not self.input_box,active,self.cfg)
        status = self.link.status
        listening = self.audio.notice.get('wakeStatus','Starting') if allowed and active else (
            'Allow wake listening in tray' if allowed and self.wake else 'Wake off')
        ready = 'CPU' in self.audio.notice.get('speech','') and (not active or listening.startswith('Listening'))
        status.update(shortcut=shortcut,wakeStatus=listening,engine=self.audio.notice.get('detectors','Starting')+' · '+listening,
            level=f'{self.audio.level:.3f} RMS · gain {self.audio.gain:.1f}×',lastTrigger=self.last_method,
            state='Muted' if self.cfg.get('mute') else 'Paused' if not allowed else
            'Ready' if ready and (active or ok) else 'Check speech, wake and shortcut')
        mic = status.get('mic','Closed')
        self.mic.setText('Mic · '+mic)
        self.details.setText(status.get('speech','Speech idle')+' · '+status['wakeStatus'])
        self.summary.setText((status['state']+' · '+shortcut) if self.link.online else self.connection)
        self.tray.setToolTip(('Chrona · '+self.summary.text()+'\nMic · '+mic)[:125])

    def toggle_voice(self):
        enabled = not self.cfg.get('speak',True)
        self.cfg['speak'] = enabled
        self.file.write_text(json.dumps(self.cfg),encoding='utf8')
        card=self.logo.card
        card.voice.setText('Mute' if enabled else 'Unmute')
        self.speaker.stop_voice()
        card.speaking=False
        if enabled and self.turn and card.final:
            self.speak(card.text)

    def speak(self,text):
        if self.armed and self.turn and self.cfg.get('speak',True) and text and unlocked():
            self.logo.card.speaking=True
            self.speaker.say(self.turn,text)

    @staticmethod
    def address_preview(text):
        import re
        result=text.strip().rstrip('.।').casefold()
        result=re.sub(r'\s+(?:at the rate|at sign|at|ऐट|एट)\s+','@',result)
        result=re.sub(r'\s+(?:dot|डॉट)\s+','.',result)
        result=re.sub(r'\s*([@.])\s*',r'\1',result)
        return result if re.fullmatch(r'[a-z0-9_.+-]+@[a-z0-9.-]+\.[a-z]{2,63}',result) else ''

    def respond(self):
        if not self.armed or not self.finished or not self.turn or self.input_box or not unlocked():
            return
        pending=self.mail
        requested=self.pending_chat
        self.trigger()
        self.reply=pending
        self.pending_chat=requested

    def cancel(self):
        self.speaker.stop_voice()
        self.mail = self.reply = self.pending_chat = None
        if self.input_box:
            self.input_box.reject()
        if self.turn:
            self.turn.cancel()
            if self.link.online:
                self.link.out.put(dict(type='cancel'))
        if getattr(self,'starting',None):
            self.stop_music()
        self.turn = None
        self.audio.cancel()
        self.logo.dismiss()
        if hasattr(self,'paint'):
            self.paint.stop()

    def trigger(self,turn=None):
        if not self.armed or not unlocked():
            return
        self.speaker.stop_voice()
        self.mail = self.reply = self.pending_chat = None
        if self.turn and self.finished:
            self.turn.cancel()
            self.logo.dismiss()
            self.paint.stop()
            self.turn = None
        if self.turn:
            if not turn:
                self.cancel()
            return
        if not turn:
            self.last_method = self.link.status.get('shortcut','Ctrl+F3')
        self.turn = turn or Turn()
        self.turn.scope=self.link.scope
        self.turn.target=screen_capture.target() if self.screen_enabled() and not self.offline() else None
        self.answer = self.title = ''
        self.finished = False
        self.logo.enter('listening')
        if not turn:
            self.audio.begin(self.turn)

    def handle(self,kind,turn,data):
        if kind == 'spoken':
            if turn is self.turn:
                self.logo.card.speaking=False
                if not data:
                    self.info('Check your Windows speech voice and output device.')
            return
        if kind == 'armed':
            if not data[0]:
                self.pending_chat = None
            if self.wake and not data[1] and self.turn:
                self.cancel()
            self.remote,self.wake = data
            self.last = time.monotonic()
            self.refresh()
        elif kind == 'network':
            self.connection = data
            if self.dialog:
                self.dialog.reject()
        elif kind == 'status':
            self.link.status[data[0]] = data[1]
        elif kind == 'update':
            if not data:
                return self.info('Already up to date.' if data=='' else 'Could not check releases. Try again later.')
            if QMessageBox.question(None,'Chrona ATC update',
                    'Version '+data+' is available. Open the official download page? Check the publisher and checksum before installing.',
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
                os.startfile('https://github.com/'+distribution.REPO+'/releases/latest')
        elif kind == 'code':
            self.dialog = QMessageBox(QMessageBox.Information,'Pair Chrona',
                'Enter this code in Chrona Settings within two minutes.\n\n'+data)
            self.dialog.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.dialog.addButton('Connect in browser',QMessageBox.ActionRole).clicked.connect(
                lambda:os.startfile(os.getenv('CHRONA_WEB_ORIGIN','http://localhost:3000').rstrip('/')+'/#pair/'+data))
            self.dialog.show()
            QTimer.singleShot(120000,self.dialog.close)
        elif kind == 'confirm':
            if self.dialog:
                self.dialog.close()
            if self.locked or not unlocked():
                self.link.approve.put((data['code'],False))
                return
            box = self.dialog = QMessageBox()
            box.setTextFormat(Qt.PlainText)
            box.setWindowTitle('Allow this account?')
            box.setText('Pair '+data['email']+' using '+data['code']+'?\n\nWhile signed in, the shortcut can open your mic. Wake listening also requires tray consent. Audio stays local. Spoken requests use your Chrona chat, configured providers and history. Local web searches send your query to Google.')
            box.setStandardButtons(QMessageBox.Yes|QMessageBox.No)
            box.setDefaultButton(QMessageBox.No)
            QTimer.singleShot(46000,box.reject)
            self.link.approve.put((data['code'],box.exec()==QMessageBox.Yes))
        elif kind == 'inputs':
            options = ['Default']+[str(i)+' · '+name for i,name in data.items()]
            choice,ok = QInputDialog.getItem(None,'Chrona','Microphone',options,0,False)
            if ok:
                self.cfg['deviceName'] = choice.split(' · ',1)[1] if choice!='Default' else None
                self.save('device',None if choice=='Default' else int(choice.split(' ')[0]))
        elif kind == 'floor':
            self.save('floor',data)
            self.info('Room noise calibrated. Try Hey Chrona.')
        elif kind == 'info':
            self.info(data)
        elif kind in ('wake','tested'):
            self.detected[data] = time.strftime('detected %H:%M:%S')
            self.last_method = 'Hey ATC' if data=='HEY_ATC' else 'Hey Chrona'
            if kind=='tested':
                self.info(self.last_method+' detected locally.')
            elif not turn.stopped.is_set():
                self.trigger(turn)
        elif kind == 'cloud':
            if self.turn and self.turn.id == turn and not self.offline():
                k,value = data
                self.handle(k,self.turn,'Check your Chrona chat, provider and connection. Please ask again.' if k=='error' else value)
        elif kind == 'thumbnail':
            if self.armed and self.turn is turn and not turn.stopped.is_set():
                self.logo.card.reader.thumbnail(data)
                self.logo.card.layout_text()
        elif not self.armed or not self.turn or self.turn is not turn or turn.stopped.is_set() or self.finished:
            return
        elif kind == 'processing':
            self.logo.enter('processing')
            QTimer.singleShot(125000,lambda:self.handle('error',turn,'Response timed out. Try again.'))
        elif kind == 'text':
            if not unlocked():
                self.cancel()
                return
            command,query = route(data)
            previous=self.recent_kind()
            plan=dialogue.plan(data,bool(previous),getattr(turn,'speech',''))
            turn.language=dialogue.language(data,self.recent[3] if previous else '',getattr(turn,'speech',''))
            if getattr(turn,'unclear',False):
                return self.handle('error',turn,'Awaaz clear nahi aayi. Ek baar phir bolo.' if turn.language=='hinglish'
                                   else 'I didn’t catch that clearly. Please say it again.')
            if not self.reply and command in ('note','question') and not self.pending_chat:
                bare=self.apps.bare(data)
                if bare:
                    command,query='app',bare
            if command in ('app','notepad'):
                self.recent=self.reply=self.pending_chat=None
                run(self.work,turn,command,query)
                return
            if command=='question' and plan['action']=='capture':
                self.reply=self.pending_chat=self.recent=None
                return self.screen_request(turn,data,plan,False)
            if command=='question' and plan['action']=='follow' and previous=='screen':
                return self.screen_request(turn,data,plan,True)
            if command=='question' and plan['action']=='clarify' and not self.reply:
                return self.handle('error',turn,'Screen ki baat kar rahe ho? “Ye page samjha do” bolo ya topic batao.'
                    if turn.language=='hinglish' else 'Do you mean the screen? Say “Explain this page” or name a topic.')
            self.recent=None
            if self.reply and command not in ('note','cancel'):
                self.title='Chrona'
                reply=self.reply
                if reply.get('mail')=='recipient' and self.address_preview(data):
                    # Provide a short window to stop a misheard address before any API call.
                    preview=self.address_preview(data)
                    self.logo.answer('Check recipient',f'{preview}\n\nSending in 8 seconds. Close or cancel to stop.',
                                     choices=[('Cancel',self.cancel)])
                    self.logo.card.waiting=True
                    self.speak('Sending to '+preview.replace('@',' at ').replace('.',' dot ')+'.')
                    def submit():
                        if self.turn is turn and self.armed and not turn.stopped.is_set() and unlocked():
                            self.speaker.stop_voice()
                            self.logo.enter('processing')
                            self.ask(preview,reply['chat'],reply.get('replyTo'))
                    QTimer.singleShot(8000,submit)
                else:
                    self.ask(data,reply['chat'],reply.get('replyTo'))
            elif command == 'stop':
                if not self.offline() and self.pending_chat:
                    self.ask('Cancel',self.pending_chat)
                else:
                    self.cancel()
            elif command == 'cancel':
                self.cancel()
            elif command == 'note':
                self.handle('error',turn,query)
            elif command == 'question':
                self.title = query if query.isascii() else 'Chrona'
                if not self.offline():
                    self.ask(query)
                else:
                    run(self.work,turn,command,query)
            else:
                run(self.work,turn,command,query)
        elif kind in ('frame','capture_failed'):
            if getattr(turn,'restore',False):
                self.logo.show()
            if (kind=='frame' and self.screen_enabled() and self.armed and turn.scope==self.link.scope
                    and turn.target and turn.target==screen_capture.target()):
                text,packet=data
                self.ask(text,screen=packet)
            else:
                errors={
                    'blank':('The window looks blank. Zoom in or switch to a readable view.','Window clear nahi hai. Zoom karke dobara try karo.'),
                    'size':('Try a smaller window or a shorter page.','Chhoti window ya chhota page try karo.'),
                    'protected':('This window cannot be shared.','Ye window share nahi ho sakti.')}
                fallback=('The window changed, is protected or is unavailable. Focus it and try again.',
                          'Window badal gayi ya protected hai. Sahi window select karke try karo.')
                self.handle('error',turn,errors.get(data if kind=='capture_failed' else '',fallback)[turn.language=='hinglish'])
        elif kind == 'part':
            if data is None:
                self.answer = ''
            elif isinstance(data,str) and len(self.answer)+len(data)<=16000:
                self.answer += data
                if not self.paint.isActive():
                    self.paint.start()
        elif kind == 'end':
            if isinstance(data,dict):
                chat = data.get('chat')
                turn.language=data.get('language',getattr(turn,'language','english'))
                if data.get('analysis') or (chat and not data.get('ask') and not data.get('task')):
                    self.recent=(self.link.scope,time.monotonic()+300,'screen' if data.get('analysis') else 'chat',turn.language)
                self.pending_chat = chat if data.get('ask') else None
                self.mail = data if data.get('mail') else None
                self.answer,images = structured(data['text'],data.get('task') or {})
                choices = []
                if chat:
                    label = 'Connect Gmail' if data.get('target')=='gmail' else 'Open in Chrona'
                    choices.append((label,lambda:open_chat(chat,data.get('target','chat'))))
                    if data.get('ask'):
                        choices.extend([('Enter address' if data.get('mail')=='recipient' else 'Add input',lambda:self.follow(chat)),('Cancel',lambda:self.follow(chat,True))])
                self.display(True,choices)
                if self.mail:
                    self.logo.card.waiting=True
                    QTimer.singleShot(599000,lambda:self.cancel() if self.turn is turn else None)
                if images:
                    run(thumbnails,images,turn,self.event.emit)
            else:
                self.display(True)
        elif kind == 'music':
            self.music(turn,*data)
        elif kind == 'done':
            self.finished = True
            self.logo.enter('done')
            self.speak('Ho gaya.' if getattr(turn,'language','')=='hinglish' else 'Done.')
            QTimer.singleShot(1200,lambda:self.cancel() if self.turn is turn else None)
        elif kind == 'cancel':
            self.cancel()
        elif kind == 'error':
            self.paint.stop()
            self.finished = True
            turn.cancel()
            if getattr(turn,'language','')=='hinglish':
                data={'Check your Chrona chat, provider and connection. Please ask again.':'Chrona ki pairing aur connection check karke dobara try karo.',
                      'Response timed out. Try again.':'Response mein timeout ho gaya. Dobara try karo.',
                      'Could not complete that action. Check the app or folder.':'App ya folder check karke dobara try karo.',
                      'Spotify controls are available through the manual Spotify add-on.':'Spotify ke liye manual add-on use karo.'}.get(data,data)
            if getattr(turn,'screen',False) and self.link.online:
                self.link.out.put(dict(type='cancel'))
            self.logo.answer('Chrona',data)
            self.speak(data)
            self.audio.resume()

    def ask(self,query,chat=None,reply_to=None,screen=None):
        if not self.turn or not self.armed or not unlocked():
            return
        if self.cfg.get('cloud') is False and 'offline' not in self.cfg:
            if QMessageBox.question(None,'Chrona','Use your website chat, saved history and configured providers for spoken text? Audio stays local.',QMessageBox.Yes|QMessageBox.No,QMessageBox.No) != QMessageBox.Yes:
                self.cancel()
                return
            self.cfg['cloud'] = True
            self.file.write_text(json.dumps(self.cfg),encoding='utf8')
        if self.turn and self.armed and unlocked():
            packet=dict(type='question',turn=self.turn.id,text=query,source='desktop',chat=chat,replyTo=reply_to,
                        input=bool(chat),speech=getattr(self.turn,'speech',''))
            if screen is not None:
                if self.turn.stopped.is_set() or not self.screen_enabled() or self.link.scope!=self.turn.scope:
                    return self.cancel()
                packet.update(screen=screen,scope=self.turn.scope,_cancelled=self.turn.stopped)
            self.link.out.put(packet)

    def follow(self,chat,stop=False):
        previous = self.turn
        self.speaker.stop_voice()
        ref = (self.mail or {}).get('replyTo')
        text = 'Cancel'
        if not stop:
            self.audio.cancel()
            self.audio.configure(False,False,self.cfg)
            box = self.input_box = QInputDialog()
            box.setWindowTitle('Chrona')
            if (self.mail or {}).get('mail')=='recipient':
                box.setLabelText('Enter one email address. Send delivers the approved draft.')
                box.setOkButtonText('Send')
            else:
                box.setLabelText('Enter text or paste a link')
            box.setOption(QInputDialog.UsePlainTextEditForTextInput)
            accepted = box.exec()
            text = box.textValue().strip()
            self.input_box = None
            self.refresh()
            if not accepted or not text:
                return
            if route(text)[0]=='note':
                self.info(route(text)[1])
                return
        if previous is not self.turn or not self.armed or not unlocked():
            return
        self.cancel()
        self.audio.pause_for_input()
        self.turn = Turn()
        self.finished = False
        self.refresh()
        self.title,self.answer = 'Chrona',''
        self.handle('processing',self.turn,None)
        self.ask(text[:2000],chat,ref)

    def display(self,final,choices=()):
        if self.turn and not self.turn.stopped.is_set() and not self.finished and self.answer:
            self.finished = final
            self.logo.answer(self.title,self.answer,final,choices)
            if final:
                self.speak(self.answer)
                self.audio.resume()

    def work(self,turn,command,query):
        try:
            if turn.stopped.is_set() or not self.armed or not unlocked():
                return
            if command == 'question':
                local_answer(turn,query,self.event.emit)
            elif command == 'app':
                self.apps.refresh()
                found=windows_apps.resolve(query,self.apps.apps)
                if len(found)!=1:
                    hi=turn.language=='hinglish'
                    msg=(('Is naam ki multiple apps hain. Poora naam bolo.' if hi else 'Several apps have that name. Please say the full name.')
                         if found else ('Ye app installed list mein nahi mili. Start menu ka naam bolo.' if hi else 'I couldn’t find that app. Try the name shown in Start.'))
                    names=windows_apps.suggestions(query,self.apps.apps)
                    if names:
                        msg+='\n\n'+' · '.join(names)
                    self.event.emit('error',turn,msg)
                elif self.armed and self.turn is turn and unlocked() and turn.once(lambda:windows_apps.launch(found[0])):
                    self.event.emit('done',turn,None)
            elif command == 'music':
                matches = find_music(self.cfg.get('folder'),query,turn.stopped)
                self.event.emit('music',turn,(matches,query))
            elif command in ('search','notepad') and turn.once(lambda:launch(command,query)):
                self.event.emit('done',turn,None)
        except Exception:
            msg = ('Local Q&A unavailable. Start Ollama and install the selected model.' if command=='question'
                   else 'Could not complete that action. Check the app or folder.')
            self.event.emit('error',turn,msg)

    def stop_music(self):
        self.starting = None
        if self.player:
            self.player.stop()
            self.player.deleteLater()
            self.player = None

    def search_track(self,turn,query):
        if self.turn is turn and self.armed:
            self.finished = False
            run(self.work,turn,'search',query)

    def music(self,turn,matches,query):
        if not matches:
            self.finished = True
            self.audio.resume()
            message=('Gaana nahi mila. Local folder select karo ya web par search karo.' if getattr(turn,'language','')=='hinglish'
                     else 'Track not found. Choose a local folder or search on the web.')
            self.speak(message)
            self.logo.answer('Chrona',message,
                choices=[('Music folder',self.folder),('Web search',lambda:self.search_track(turn,query))])
        elif len(matches)>1:
            self.finished = True
            self.audio.resume()
            def select():
                items = [str(p.relative_to(self.cfg['folder'])) for p in matches]
                item,ok = QInputDialog.getItem(None,'Local music','Which recording?',items,0,False)
                if ok and turn is self.turn:
                    self.finished = False
                    self.audio.pause_for_input()
                    self.music(turn,[matches[items.index(item)]],query)
            self.speak('Several tracks match. Choose the recording to play.')
            self.logo.answer('Several tracks match','Choose the recording to play.',choices=[('Choose track',select)])
        else:
            def play():
                from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QMediaDevices
                self.stop_music()
                if QMediaDevices.defaultAudioOutput().isNull():
                    raise OSError()
                player = self.player = QMediaPlayer(self)
                self.starting = turn
                player.setAudioOutput(QAudioOutput(player))
                def check(position):
                    if self.starting is turn and position>0 and player.isPlaying():
                        self.starting = None
                        self.handle('done',turn,None)
                def failed(*_):
                    if self.starting is turn:
                        self.stop_music()
                        self.handle('error',turn,'Playback failed. Check the file and audio output.')
                player.positionChanged.connect(check)
                player.errorOccurred.connect(failed)
                player.setSource(QUrl.fromLocalFile(str(matches[0])))
                player.play()
                QTimer.singleShot(8000,failed)
            try:
                turn.once(play)
            except Exception:
                self.handle('error',turn,'No available audio output or local media decoder.')

    def shutdown(self):
        self.close_browser()
        self.remote = self.armed = False
        self.audio.configure(False,False,self.cfg)
        self.speaker.shutdown()
        self.audio.shutdown()
        self.link.stop.set()
        self.link.pair.set()
        self.link.join(.5)
        self.native.shutdown()
        self.cancel()
        self.stop_music()
        self.tray.hide()
        self.audio.restart.set()


def main():
    import multiprocessing
    multiprocessing.freeze_support()
    app = QApplication(sys.argv)
    try:
        distribution.configure()
    except Exception:
        if '--check' not in sys.argv:
            QMessageBox.critical(None,'Chrona ATC','Invalid installation. Reinstall from the official release.')
        raise SystemExit(1)
    app.setQuitOnLastWindowClosed(False)
    reduced,contrast = accessibility()
    logo = Logo(reduced or '--reduced' in sys.argv)
    if contrast:
        logo.card.setStyleSheet('#panel {background:black; border:2px solid white;} QLabel,QPushButton,QTextBrowser {color:white; background:black;}')
    if '--check-models' in sys.argv:
        from models import MODELS
        from audio import keyword
        from faster_whisper import WhisperModel
        import numpy as np
        import soxr, sounddevice
        from phonetic import Phonetic
        Phonetic().feed(np.zeros(320,dtype='float32'))
        kw = keyword(.25)
        sample = soxr.resample(np.zeros(48000,dtype='float32'),48000,16000)
        stream = kw.create_stream()
        stream.accept_waveform(16000,sample)
        while kw.is_ready(stream):
            kw.decode_stream(stream)
        size = sys.argv[sys.argv.index('--model')+1] if '--model' in sys.argv else 'base'
        if size not in ('tiny','base','small'):
            raise ValueError('Invalid speech model')
        model = WhisperModel(str(MODELS/size),device='cpu',compute_type='int8',local_files_only=True)
        list(model.transcribe(sample,language='en',vad_filter=True)[0])
        print('Verified Hey Chrona + Hey ATC model, resampler, Whisper and VAD runtimes')
        return
    if '--check' in sys.argv:
        print('Logo decoded',logo.image.size())
        return
    if '--demo' in sys.argv:
        demo(logo,'--action' in sys.argv)
        QTimer.singleShot(5500 if '--action' in sys.argv else 16000,app.quit)
    else:
        instance = primary()
        if not instance:
            return
        if distribution.VERSION!='development' and not distribution.setup():
            return
        assistant = Assistant(logo)
        if distribution.VERSION!='development':
            from channel import key
            if not key(False):
                assistant.pair()
            else:
                assistant.info('Speech models verified. Reconnecting to Chrona…')
        app.aboutToQuit.connect(assistant.shutdown)
    app.exec()


if __name__ == '__main__':
    main()
