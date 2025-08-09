import logging
import csv
import time
import random
import requests
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from requests.adapters import HTTPAdapter
import concurrent.futures

logging.basicConfig(level=logging.INFO, format='[%(levelname)s] %(message)s')

BASE_URL = "https://mangabuff.ru"
EMAIL = "hskwbd69@gmail.com"      # ваш email
PASSWORD = "hskwbd69@gmail.com"    # ваш пароль
OUTPUT_PROCESSED_FILE = "user_cards.csv"

def selenium_login():
    chrome_options = Options()
    chrome_options.add_argument("--start-maximized")
    chrome_options.add_argument("--headless")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--lang=ru")
    driver = webdriver.Chrome(options=chrome_options)
    wait = WebDriverWait(driver, 15)
    logging.info("Открываем главную страницу.")
    driver.get(BASE_URL)
    login_link = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "a.header-login")))
    login_link.click()
    email_input = wait.until(EC.presence_of_element_located((By.NAME, "email")))
    password_input = wait.until(EC.presence_of_element_located((By.NAME, "password")))
    email_input.send_keys(EMAIL)
    password_input.send_keys(PASSWORD)
    login_button = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "button.login-button")))
    login_button.click()
    wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "div.header-profile.dropdown__trigger")))
    return driver

def selenium_cookies_to_requests(driver, session):
    for cookie in driver.get_cookies():
        session.cookies.set(cookie["name"], cookie["value"])

def robust_get(url, session, referer=None, max_retries=5):
    sleep_base = random.uniform(0.2, 0.6)
    tries = 0
    while tries < max_retries:
        try:
            if referer:
                session.headers['Referer'] = referer
            resp = session.get(url)
            if resp.status_code in (429, 403):
                wait_time = sleep_base * (tries + 1) * 3
                logging.warning(f"{resp.status_code}: Бан/лимит на {wait_time:.1f} сек ({url})")
                time.sleep(wait_time)
                tries += 1
                continue
            resp.raise_for_status()
            time.sleep(random.uniform(0.6, 1.05))
            return resp.text
        except requests.RequestException as e:
            logging.warning(f'Ошибка запроса {e} {url}, retry={tries+1}')
            time.sleep(sleep_base * (tries + 1))
            tries += 1
    return None

def count_pages(url, session):
    html = robust_get(url, session)
    if not html:
        return 1
    soup = BeautifulSoup(html, 'html.parser')
    pagination = soup.find('ul', class_='pagination')
    if pagination:
        pages = pagination.find_all('a')
        try:
            return int(pages[-2].text.strip())
        except (ValueError, IndexError):
            return 1
    return 1

def parse_cards(html):
    soup = BeautifulSoup(html, 'html.parser')
    cards = []
    for wrapper in soup.find_all('div', class_='manga-cards__item-wrapper'):
        rank = wrapper.get('data-rank', '').strip()
        item = wrapper.find('div', class_='manga-cards__item')
        if item:
            card_name = item.get('data-name', '').strip()
            card_id = item.get('data-card-id', '').strip()
            if card_id:
                card_link = f"{BASE_URL}/cards/{card_id}/users"
                cards.append({
                    "card_name": card_name,
                    "card_id": card_id,
                    "card_link": card_link,
                    "rank": rank
                })
    return cards

def get_user_cards(username, session, filter_type):
    base_url = f"{BASE_URL}/users/{username}/cards"
    if filter_type == "lock":
        base_url += "?lock=1"
    elif filter_type == "open":
        base_url += "?lock=0"
    if '?' in base_url:
        pages_url = base_url + '&'
    else:
        pages_url = base_url + '?'

    total_pages = count_pages(base_url, session)
    logging.info(f"Пользователь '{username}': найдено страниц карточек: {total_pages} (фильтр: {filter_type})")
    all_cards = []
    for page in range(1, total_pages + 1):
        page_url = f"{pages_url}page={page}"
        html = robust_get(page_url, session, referer=base_url)
        if html:
            cards = parse_cards(html)
            all_cards.extend(cards)
    logging.info(f"Найдено карточек у пользователя '{username}': {len(all_cards)} (фильтр: {filter_type})")
    return all_cards

def get_wants_count_for_page(base_url, page, session):
    url = f"{base_url}?page={page}"
    html = robust_get(url, session, referer=base_url)
    if html:
        soup = BeautifulSoup(html, 'html.parser')
        return len(soup.find_all(class_='profile__friends-item'))
    return 0

def count_wants(card_id, session):
    base_url = f"{BASE_URL}/cards/{card_id}/offers/want"
    pages = count_pages(base_url, session)
    if pages <= 1:
        return get_wants_count_for_page(base_url, 1, session)
    full_pages_total = (pages - 1) * 60
    last_page_count = get_wants_count_for_page(base_url, pages, session)
    return full_pages_total + last_page_count


def process_card(card, session):
    card_name = card.get("card_name", "")
    card_id = card.get("card_id", "")
    card_link = card.get("card_link", "")
    card_rank = card.get("rank", "")
    wants = count_wants(card_id, session)
    return (card_name, card_id, card_link, card_rank, wants)

def initialize_csv(filename):
    with open(filename, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(["card_name", "card_id", "card_link", "rank", "wants"])
    logging.info(f"Файл {filename} инициализирован.")

def append_processed_cards_to_csv(processed_cards, filename):
    with open(filename, 'a', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerows(processed_cards)
    logging.info(f"Записано {len(processed_cards)} карточек в файл {filename}")

def chunked(lst, n):
    for i in range(0, len(lst), n):
        yield lst[i:i+n]

def ask_user():
    username = ""
    while not username:
        username = input("Введите TARGET_USERNAME (числовой ID): ").strip()
    print("\nФильтрация карточек:")
    print("1 - Все карточки")
    print("2 - Только закрытые карточки")
    print("3 - Только открытые карточки")
    option = ""
    while option not in ("1", "2", "3"):
        option = input("Что парсить? (1/2/3): ").strip()
    if option == "1":
        filter_type = "all"
    elif option == "2":
        filter_type = "lock"
    else:
        filter_type = "open"
    return username, filter_type

def main():
    username, filter_type = ask_user()
    initialize_csv(OUTPUT_PROCESSED_FILE)
    session = requests.Session()
    # Убрали User-Agent и Accept-Language!
    adapter = HTTPAdapter(pool_connections=10, pool_maxsize=10)
    session.mount('https://', adapter)
    session.mount('http://', adapter)
    try:
        driver = selenium_login()
        selenium_cookies_to_requests(driver, session)
    except Exception as e:
        logging.error("Невозможно авторизоваться. Завершаем выполнение.")
        return
    finally:
        driver.quit()
    cards = get_user_cards(username, session, filter_type)
    if not cards:
        logging.info("Нет карточек для обработки.")
        return
    total_processed = 0
    for batch in chunked(cards, 50):  # чанки по 50 карточек
        batch_results = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(process_card, card, session) for card in batch]
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                batch_results.append(result)
                total_processed += 1
        append_processed_cards_to_csv(batch_results, OUTPUT_PROCESSED_FILE)
        logging.info(f"Обработано уже {total_processed} карточек (текущий чанк: {len(batch_results)})")
    logging.info("Скрипт завершил работу.")

if __name__ == "__main__":
    main()