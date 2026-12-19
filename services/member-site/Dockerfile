# Member-login training site — Python 3 stdlib ONLY (no pip installs).
# Real member accounts persist in SQLite on the /data volume.
FROM python:3.12-slim

WORKDIR /app
COPY app.py sales_snapshot.py sales_backfill.py sales_grants.py process_pending_orders.py README.md apps.html phone.html connectivity.html ssk.html sskpython-briefcase.zip cport.html cport-python.zip cportlightning.html cport-lightening.zip emsapp.html bluetooth.html bluetooth-checkin.zip openscad.html openscad-projects.zip words.html words_generator.py blocks.html stream.html stream_receiver.py fsh.html streamapp.html streammic-briefcase.zip root.html pythoncloud.html python-cloud-1zillion-tb.zip appletvremote.html appletv-remote-python.zip appletv.html ares.html xbox.html xbox-aws-s3.zip wyze.html wyze-app.zip wifi.html python-wifi-1zilltb.zip playstation.html playstation-python-1ziltb.zip linelock.html linelock-lan.zip vahealth.html va-health.zip optuna.html optuna-study.zip soullineage.html soul-lineage-python.zip bitkey.html bitkey.zip prototypes.html apple-air-prototypes.zip apple-air-product-pitch.pdf lanicloud.html lan-icloud.zip emspackage.html phonolium.html prototypes-store.html flexlegal.html flexlegal-home-01.jpg flexlegal-home-02.jpg flexlegal-home-03.jpg flexlegal-home-04.jpg flexlegal-home-05.jpg flexlegal-home-06.jpg flexlegal-home-07.jpg flexlegal-home-08.jpg flexlegal-home-09.jpg flexlegal-home-10.jpg flexlegal-home-11.jpg flexlegal-home-12.jpg flexlegal-home-13.jpg flexlegal-home-14.jpg flexlegal-home-15.jpg protocoltests.html protocol-test-q5.pdf protocol-test-q9.pdf protocol-test-q13.pdf npiprofiles.html npi-robert-vela.pdf npi-ritu-sahni.pdf dossier.html master-dossier.docx master-timeline.docx master-operations.docx actor-profile-section.docx celltowerlan.html encrypt-cell-tower-lan.pdf gcloud.html appsync.html guards.html wrapper.html memberwrapper-briefcase.zip privacy.html securecheckout.html payments.html awsapi.html fraud.html melissa.html ubereats.html dochub.html funds.html awsfeed.html militaryrecords.html militaryrecords-sf601-page1.jpg militaryrecords-sf601-page2.jpg spiritconfirmed.html spirit-confirmed-01.jpg spirit-confirmed-02.jpg spirit-confirmed-03.jpg spirit-confirmed-04.jpg spirit-confirmed-05.jpg spirit-confirmed-06.jpg spirit-confirmed-07.jpg spirit-confirmed-08.jpg spirit-confirmed-09.jpg spirit-confirmed-10.jpg spirit-confirmed-11.jpg spirit-confirmed-12.jpg spirit-confirmed-13.jpg spirit-confirmed-14.jpg screenshots.html legal-name-change.pdf accountscenter.html vault.html attackwatch.html attackwatch-fleet-graph.png attackwatch-social-graph.png ziltbphone.html airecosystem.html airecosystemwatch.html airecosystemcomputer.html airecosystemquestions.html ./
COPY app_pkg/ ./app_pkg/
COPY screenshots/ ./screenshots/
COPY bodypalace/ ./bodypalace/
COPY prototypes/ ./prototypes/
COPY airecosystem/ ./airecosystem/
COPY assets/ ./assets/

ENV PYTHONUNBUFFERED=1 \
    BASE_PATH=/members \
    MEMBERS_DB_PATH=/data/members.db \
    CONTENT_DIR=/data/content \
    UPLOADS_DIR=/data/uploads \
    PORT=8000

EXPOSE 8000
CMD ["python3", "app.py"]
