import os
import re

def clean_music_filenames(filename):
    # 1. Bracketed Fluff
    bracket_fluff = r'(?i)[\[\(]\s*(?:offi?cial|audio|video|visualizer|lyrics?|m[_\/⧸]v|sub|youtube\s*edit\s*ver\.?)\s*[\]\)]'
    cleaned = re.sub(bracket_fluff, '', filename)
    
    # 2. Phrase Fluff
    phrase_fluff = r'(?i)\b(?:offi?cial(?:\s+(?:hd|4k|8k))?(?:\s*music)?(?:\s*(?:video|audio|visualizer))?|lyric(?:al)?(?:\s*video)?|video\s*lyrics?|music\s*video|music\s*clip|full\s+(?:song|video|audio)(?:\s+song)?|video\s+song|lyrics?|m[_\/⧸]v|youtube\s*edit\s*ver\.?)\b'
    cleaned = re.sub(phrase_fluff, '', cleaned)
    
    # 3. Artifact Cleanup
    cleaned = re.sub(r'[\[\(\{]\s*[\]\)\}]', '', cleaned)      
    cleaned = re.sub(r'\s{2,}', ' ', cleaned)                  
    cleaned = re.sub(r'(?:[-_｜|：:]\s*)+(?=\.)', '', cleaned)  
    cleaned = re.sub(r'^[\s\-_｜|：:]+', '', cleaned)            
    cleaned = re.sub(r'\s+\.', '.', cleaned)                   
    
    return cleaned.strip()

def process_music_folder(folder_path):
    if not os.path.exists(folder_path):
        print(f"Error: Could not find the folder '{folder_path}'. Please check the path.")
        return

    print(f"Scanning folder: {folder_path}\n" + "="*50)
    
    for filename in os.listdir(folder_path):
        old_filepath = os.path.join(folder_path, filename)
        
        if os.path.isfile(old_filepath):
            cleaned_name = clean_music_filenames(filename)
            
            if filename != cleaned_name:
                print(f"Original : {filename}")
                print(f"Cleaned  : {cleaned_name}")
                print("-" * 50)
                
                # --- TO ACTUALLY RENAME, UNCOMMENT THE NEXT TWO LINES ---
                # new_filepath = os.path.join(folder_path, cleaned_name)
                # os.rename(old_filepath, new_filepath)

# Your specific path
target_folder = "/home/aneesh/Music" 
process_music_folder(target_folder)