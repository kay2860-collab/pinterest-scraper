import streamlit as st
import pandas as pd
from playwright.sync_api import sync_playwright
import time
import requests
import nest_asyncio
from google import genai
from google.genai import types

import sys
import asyncio
import os

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

# Streamlit in combination with async libraries like Playwright sometimes requires nest_asyncio
nest_asyncio.apply()

@st.cache_resource(show_spinner=False)
def install_playwright():
    if sys.platform.startswith('linux'):
        os.system("playwright install chromium")

install_playwright()

def scrape_pinterest(keyword, max_images=5):
    images_data = []
    with sync_playwright() as p:
        # Launch Chromium headless
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            viewport={'width': 1920, 'height': 1080}
        )
        page = context.new_page()
        try:
            url = f"https://www.pinterest.com/search/pins/?q={keyword}&rs=typed"
            page.goto(url, timeout=30000)
            
            # Wait for main image elements to be present
            page.wait_for_selector('img', timeout=15000)
            time.sleep(2)
            
            # Scroll down to trigger lazy loading of images
            for _ in range(3):
                page.mouse.wheel(0, 1000)
                time.sleep(1)
                
            imgs = page.locator('img').all()
            for img in imgs:
                if len(images_data) >= max_images:
                    break
                    
                src = img.get_attribute('src')
                alt = img.get_attribute('alt') or "분석 대상 이미지"
                
                # Filter useful images based on dimensions inside URL
                if src and ('236x' in src or '474x' in src or '736x' in src or 'originals' in src):
                    hires_src = src.replace('236x', '736x').replace('474x', '736x')
                    # Avoid duplicate URLs
                    if not any(d['url'] == hires_src for d in images_data):
                        images_data.append({"title": alt, "url": hires_src})
        except Exception as e:
            st.error(f"스크래핑 중 문제가 발생했습니다: {e}")
            print(f"Scraping error: {e}")
        finally:
            browser.close()
            
    return images_data

def analyze_image(api_key, image_url):
    try:
        # Fetch the image safely
        response = requests.get(image_url, timeout=10)
        response.raise_for_status()
        
        # Initialize Gemini Client
        client = genai.Client(api_key=api_key)
        
        prompt = """
        이 이미지를 시각적으로 분석해서 다음 세 가지 정보를 정확하게 추출해주세요.
        다른 내용은 절대 말하지 말고, 반드시 아래 3줄의 형식에 맞춰서 답변하세요.
        
        조형적 특징: [곡선, 직선 중 더 지배적인 것 또는 혼합 등]
        핵심 컬러: [주요 색상 1-2개]
        재질감: [예: 매끄러움, 거침, 광택, 매트함 등]
        """
        
        res = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=[
                prompt, 
                types.Part.from_bytes(data=response.content, mime_type='image/jpeg')
            ]
        )
        
        text = res.text
        shape, color, texture = "N/A", "N/A", "N/A"
        
        # Parse the structured response
        for line in text.strip().split('\n'):
            line = line.strip()
            if line.startswith("조형적 특징:"):
                shape = line.split(":", 1)[1].strip()
            elif line.startswith("핵심 컬러:"):
                color = line.split(":", 1)[1].strip()
            elif line.startswith("재질감:"):
                texture = line.split(":", 1)[1].strip()
                
        return shape, color, texture
        
    except Exception as e:
        return "분석 실패", "분석 실패", f"분석 오류: {e}"

# Streamlit Page Configuration
st.set_page_config(page_title="Pinterest 디자인 분석기", layout="wide", page_icon="📌")
st.title("📌 핀터레스트 실시간 스크래퍼 & 디자인 분석기")
st.markdown("키워드를 검색하면 핀터레스트에서 최신 이미지를 수집하고, **Google Gemini AI**가 디자인 특징을 자동 분석합니다.")

with st.sidebar:
    st.header("⚙️ 분석 설정")
    api_key = st.text_input("Gemini API Key", type="password", help="이미지 분석을 위해 API 키가 필요합니다.")
    st.markdown("[🗝️ 구글 AI Studio에서 무료 발급받기](https://aistudio.google.com/app/apikey)")
    
    st.divider()
    num_images = st.slider("수집할 이미지 개수", min_value=1, max_value=10, value=3, help="많을수록 수집 및 분석에 시간이 더 걸립니다.")

# Main Input
keyword = st.text_input("🔍 검색할 키워드를 입력하세요", placeholder="예: 미니멀 인테리어, 모던 포스터 디자인, 패키지 디자인")

if st.button("🚀 스크래핑 및 디자인 분석 시작", type="primary"):
    if not api_key:
        st.warning("⚠️ 왼쪽 사이드바에 Gemini API Key를 먼저 입력해주세요!")
    elif not keyword:
        st.warning("⚠️ 검색어를 위에 입력해주세요!")
    else:
        # Step 1: Scraping
        with st.spinner(f"🌐 Pinterest에서 '{keyword}' 이미지 검색 중... (약 10~20초 소요)"):
            images = scrape_pinterest(keyword, num_images)
            
        if not images:
            st.error("❌ 이미지를 수집하지 못했습니다. 검색어를 구체적으로 변경하거나 잠시 후 다시 시도해주세요. (핀터레스트 접속 이슈일 수 있습니다.)")
        else:
            st.success(f"✅ {len(images)}개의 이미지를 성공적으로 찾았습니다! AI 시각 분석을 곧바로 시작합니다.")
            
            # Step 2: Image Analysis
            results = []
            progress_bar = st.progress(0)
            
            for i, img_data in enumerate(images):
                with st.spinner(f"🤖 이미지 {i+1}/{len(images)} AI 분석 중..."):
                    shape, color, texture = analyze_image(api_key, img_data['url'])
                    results.append({
                        "이미지 프리뷰": img_data['url'],
                        "이미지 제목": img_data['title'],
                        "조형적 특징": shape,
                        "핵심 컬러": color,
                        "재질감": texture
                    })
                progress_bar.progress((i + 1) / len(images))
                
            # Step 3: Format and Display
            st.subheader("📊 통합 분석 결과 대시보드")
            
            df = pd.DataFrame(results)
            # Display gracefully handling images using new Streamlit ImageColumn
            st.dataframe(
                df,
                column_config={
                    "이미지 프리뷰": st.column_config.ImageColumn(
                        "이미지 썸네일", help="원본 이미지 미리보기"
                    )
                },
                hide_index=True,
                use_container_width=True,
                height=400
            )
            
            st.balloons()
