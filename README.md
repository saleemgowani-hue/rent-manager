# SN Rent Manager — Rental Property Management Software
SN Softech Solutions · 9993199719

## Features
- Property add (Shop, Godown, House, Flat, Office, Land, Other) with address
- Tenant add: name, mobile, monthly rent, deposit, purana baki, start date
- Rent Receive: amount, date, mode (Cash/UPI/Bank/Cheque), kis mahine ka
- Har mahine ka rent apne aap judta hai, phir Total Due, Received aur Balance dikhta hai
- Property Wise: har property ke tenants, rent, received, balance, payment history
- Tenant Wise: list, search, aur poora month-wise Ledger
- Dashboard: total rent, received, baki, vacant properties, kis tenant ka kitna baki hai
- WhatsApp reminder button, date wise collection report, Excel export
- Password login

## Streamlit Cloud par deploy (cloud database ke saath)
1. **Supabase** (free) par naya project banayein, phir Project Settings > Database > Connection string (URI, *Session pooler*) copy karein.
2. Ye files GitHub repo mein upload karein: `app.py`, `requirements.txt`.
3. share.streamlit.io par New app banayein, repo chunein, main file `app.py` rakhein.
4. App > Settings > **Secrets** mein `secrets.toml.example` wala content paste karein (password, owner name, DATABASE_URL).
5. Tables apne aap ban jayengi.

DATABASE_URL na dene par app local SQLite file (`rent_data.db`) use karega. Ye computer par chalane ke liye theek hai, lekin Streamlit Cloud par restart hone par SQLite ka data mit sakta hai. Isliye cloud par Supabase zaroor lagayein.

## Local chalane ke liye
```
pip install -r requirements.txt
streamlit run app.py
```
Default password: `admin123` (secrets mein APP_PASSWORD set karke badlein)

## Desktop Icon (Windows laptop)
App mein login karke side menu se **🖥️ Desktop Icon (Windows)** button dabayein, ya repo se `SN_Rent_Manager_Desktop_Icon.bat` download karein.
File par double-click karein. Laptop ke Desktop aur Start Menu mein "SN Rent Manager" icon ban jayega. Icon dabane par app Chrome/Edge ki alag window mein khulega.
Agar Windows "Windows protected your PC" dikhaye, to **More info** → **Run anyway** dabayein.

## PDF Reports aur Password
- Har report, tenant ledger aur bijli bill list ka **Excel** aur **PDF** dono download milta hai.
- Side menu mein **🔑 Password Change** se password badlein. Naya password database mein encrypted save hota hai
  (iske baad Secrets wala APP_PASSWORD use nahi hota).
