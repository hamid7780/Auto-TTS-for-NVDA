"""Regression tests for Ukrainian/Russian Cyrillic routing."""
import unittest
from unittest.mock import patch
from synthDrivers.autoTTS import languageDetection as ld


class UkrainianRussianTests(unittest.TestCase):
    def route(self, text, mode='word', guess=None, **options):
        settings = dict(defaultLang='uk', granularityMode=mode,
                        scriptSettings={'Cyrillic':'ru', 'Latin':'en'},
                        statisticalLanguages={'uk':'uk','ru':'ru','en':'en'},
                        statisticalDetector=lambda text, candidates: guess)
        settings.update(options)
        sequence = list(ld.addDetectedLanguageCommands(
            text if isinstance(text, list) else [text], **settings))
        lang = settings['defaultLang']
        pieces = []
        for item in sequence:
            if isinstance(item, ld.LangChangeCommand):
                lang = item.lang
            elif isinstance(item, str):
                pieces.append((lang,item))
        self.assertEqual(''.join(t for _,t in pieces), ''.join(t for t in text if isinstance(t,str)) if isinstance(text,list) else text)
        return [(lang, t) for lang,t in pieces if t.strip()]

    def test_ukrainian_letter_evidence_beats_incorrect_model(self):
        for mode in ('word','sentence','line'):
            with self.subTest(mode=mode):
                self.assertEqual(self.route('Сьогодні гарна погода.',mode,guess='ru'), [('uk','Сьогодні гарна погода.')])

    def test_russian_letter_evidence_beats_incorrect_model(self):
        for mode in ('word','sentence','line'):
            with self.subTest(mode=mode):
                self.assertEqual(self.route('Сегодня мы читаем текст.',mode,guess='uk'), [('ru','Сегодня мы читаем текст.')])

    def test_ambiguous_short_text_stays_ukrainian(self):
        for mode in ('word','sentence','line'):
            for word in ('пошук','кнопка','назва','налаштування','так'):
                with self.subTest(mode=mode,word=word):
                    self.assertEqual(self.route(word,mode,guess='ru'), [('uk',word)])

    def test_mixed_latin_product_name(self):
        self.assertEqual(self.route('Налаштування NVDA та інші функції',guess='ru'), [('uk','Налаштування '),('en','NVDA '),('uk','та інші функції')])

    def test_two_sentences_switch(self):
        for mode in ('word','sentence','line'):
            self.assertEqual(self.route('Це українська мова.\nЭто русский язык.',mode), [('uk','Це українська мова.\n'),('ru','Это русский язык.')])

    def test_ambiguous_model_and_failure(self):
        self.assertEqual(self.route('У нас много работы',guess='ru'), [('ru','У нас много работы')])
        self.assertEqual(self.route('У нас багато роботи'), [('uk','У нас багато роботи')])

    def test_model_not_called_for_protected_nvda_text(self):
        def forbidden(*args): self.fail('NVDA vocabulary must not invoke model')
        self.assertEqual(self.route('поточна кнопка',protectedTexts={'поточна кнопка'},statisticalDetector=forbidden), [('uk','поточна кнопка')])

    def test_default_ru_still_respected(self):
        self.assertEqual(self.route('кнопка',defaultLang='ru'), [('ru','кнопка')])
        self.assertEqual(self.route('Українська мова',defaultLang='ru'), [('uk','Українська мова')])

    def test_other_cyrillic_languages_keep_existing_routing(self):
        self.assertEqual(self.route('Беларуская мова',guess='be',statisticalLanguages={'uk':'uk','ru':'ru','be':'be'}), [('be','Беларуская мова')])

    def test_only_ukrainian_profile(self):
        self.assertEqual(self.route('кнопка',defaultLang='en',statisticalLanguages={'uk':'uk','en':'en'}), [('uk','кнопка')])

    def test_profile_tags_and_keyboard(self):
        profiles={'uk':'uk-ua','ru':'ru-ru'}
        self.assertEqual(self.route('Українська',defaultLang='uk-ua',statisticalLanguages=profiles), [('uk-ua','Українська')])
        self.assertEqual(self.route([ld.CharacterModeCommand(True),'а'],activeKeyboardLang='ru-RU',statisticalLanguages=profiles,defaultLang='uk-ua'), [('ru-ru','а')])

    def test_document_tags_still_respected(self):
        self.assertEqual(self.route([ld.LangChangeCommand('ru'),'Це українська'],tagMode='preferTags'), [('ru','Це українська')])

    def test_settings_not_mutated(self):
        mapping={'Cyrillic':'ru','Latin':'en'}
        self.route('кнопка',scriptSettings=mapping)
        self.assertEqual(mapping['Cyrillic'],'ru')

    def test_short_ukrainian_rows_resist_russian_guess(self):
        examples = ('Завантаження завершено.', 'Доступ заборонено.',
                    'Пароль не знайдено.', 'Поточна папка.', 'Показ результату.',
                    'Натиснути кнопку.', 'Документ успішно збережено.',
                    'Скасувати останню команду.', 'На столах два документи.',
                    'На екранах багато тексту без позначок та назв.')
        def forbidden(*args): self.fail('Short or distinctive Ukrainian text must not invoke model')
        for mode in ('word', 'sentence', 'line'):
            for text in examples:
                with self.subTest(mode=mode, text=text):
                    self.assertEqual(self.route(text, mode, statisticalDetector=forbidden), [('uk', text)])

    def test_russian_without_distinctive_letters(self):
        examples = ('Загрузка завершена.', 'Сохранить документ.',
                    'Сегодня хорошая погода.', 'Показать содержимое папки.',
                    'Сообщение отправлено.', 'Спасибо за помощь.')
        for mode in ('word', 'sentence', 'line'):
            for text in examples:
                with self.subTest(mode=mode, text=text):
                    self.assertEqual(self.route(text, mode, guess='uk'), [('ru', text)])

    def test_ukrainian_after_russian_continuity(self):
        for mode in ('word', 'sentence', 'line'):
            self.assertEqual(self.route('Поточна папка.', mode, currentLang='ru', guess='ru'), [('uk','Поточна папка.')])

    def test_mixed_latin_short_ukrainian(self):
        self.assertEqual(self.route('Завантажити NVDA для Windows.', guess='ru'),
                         [('uk','Завантажити '), ('en','NVDA '), ('uk','для '), ('en','Windows.')])

    def test_statistical_threshold_and_margin(self):
        # Exercise the real statistical decision/cache with a simulated model.
        text = 'На столах стояли лампи та лежали карти портового району.'
        class Model:
            def __init__(self, probabilities): self.probabilities = probabilities
            def predict(self, text, k): return ['__label__ru', '__label__uk'], self.probabilities
        for probabilities, expected in (([0.80, 0.10], 'uk'), ([0.95, 0.04], 'ru')):
            ld.statisticalDetection._predict_cached.cache_clear()
            try:
                with patch.object(ld.statisticalDetection, '_load_model', return_value=Model(probabilities)):
                    self.assertEqual(self.route(text, statisticalDetector=None), [(expected, text)])
            finally:
                ld.statisticalDetection._predict_cached.cache_clear()

    def test_ambiguous_shared_word_not_forced_to_russian(self):
        for word in ('Завтра', 'Вода', 'Папка', 'Документ', 'Телефон'):
            self.assertEqual(self.route(word, guess='ru'), [('uk', word)])

    def test_disabled_statistical_detection_keeps_fallback(self):
        self.assertEqual(self.route('Сохранить документ.', useStatisticalDetection=False), [('uk','Сохранить документ.')])

    def test_short_greetings_in_both_languages(self):
        for mode in ('word', 'sentence', 'line'):
            for text, expected in (('Привет, как дела', 'ru'), ('Привіт, як справи?', 'uk'),
                                   ('Добрый вечер!', 'ru'), ('Добрий вечір!', 'uk')):
                with self.subTest(mode=mode, text=text):
                    self.assertEqual(self.route(text, mode, guess='uk'), [(expected, text)])

    def test_russian_message_with_ukrainian_timestamp(self):
        text = 'Это дополнение под Линду, то есть для Линукса., Отримано сьогодні, 17:55'
        self.assertEqual(self.route(text, guess='uk'), [
            ('ru', 'Это дополнение под Линду, то есть для Линукса., '),
            ('uk', 'Отримано сьогодні, 17:55')])

    def test_chat_row_with_mixed_status_title_and_message(self):
        text = 'Група, Всё о синтезаторах речи, Сповіщення вимкнено, Это дополнение под Линду, то есть для Линукса., Отримано сьогодні, 17:55'
        self.assertEqual(self.route(text, guess='uk'), [
            ('uk', 'Група, '), ('ru', 'Всё о синтезаторах речи, '),
            ('uk', 'Сповіщення вимкнено, '),
            ('ru', 'Это дополнение под Линду, то есть для Линукса., '),
            ('uk', 'Отримано сьогодні, 17:55')])

    def test_keep_same_language_context_across_commas(self):
        for text, expected in (('Сегодня, когда я работал, было много дел.', 'ru'),
                               ('Доступ заборонено, пароль не знайдено.', 'uk'),
                               ('Сегодня, на столе, лежало много книг.', 'ru')):
            self.assertEqual(self.route(text, guess='uk'), [(expected, text)])

    def test_comma_split_preserves_ambiguous_word_and_numeric_tokens(self):
        text = 'Привет, 123,456.78, Отримано сьогодні, 17:55'
        self.assertEqual(self.route(text, guess='uk'), [
            ('ru', 'Привет, 123,456.78, '), ('uk', 'Отримано сьогодні, 17:55')])

    def test_mixed_clause_split_disabled_with_statistics(self):
        text = 'Привет, Отримано сьогодні'
        self.assertEqual(self.route(text, useStatisticalDetection=False), [('uk', text)])

    def test_sentence_and_line_modes_keep_single_mixed_unit(self):
        text = 'Привет, Отримано сьогодні'
        for mode in ('sentence', 'line'):
            self.assertEqual(self.route(text, mode), [('uk', text)])
