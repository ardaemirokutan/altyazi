# Tizen TV paketleme ve kurulum

Gerekenler: Tizen Studio (CLI yeterli), TV'de Gelistirici modu acik (Apps ekraninda 12345 yaz, Developer mode ON, PC IP'sini gir, TV'yi yeniden baslat).

```
export PATH=$PATH:~/tizen-studio/tools/ide/bin:~/tizen-studio/tools
cd tv
sdb connect <TV_IP>
sdb devices                          # TV listede gorunmeli
tizen build-web -- .                 # .buildResult olusur (dev/ klasorunu once disari al veya -e ile haric tut)
tizen package -t wgt -s <PROFIL> -- .buildResult
tizen install -n Altyazi.wgt -t <TV_ADI>
tizen run -p AltyaziTV1.Altyazi -t <TV_ADI>
```

Not: `tv/dev/` yalnizca gelistirme icindir, pakete girmemeli: `tizen build-web -e "dev/*" -- .`

Sertifika: sonra (Tizen Studio Certificate Manager ile Samsung sertifikasi, TV DUID'i ile dagitimci sertifikasi gerekir).

Kumanda: Geri = cikis, Yukari/Asagi = yazi boyutu, OK = durum, Info veya Sari = sunucu adresi ayari.
