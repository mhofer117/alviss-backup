# alvíss-backup

````
# for development
pip install -e .
# then run
python3 -m alviss_backup
# or
python3 src/alviss_backup/main.py
````

# Planned features
* [ ] prevent duplicate runs.
* [ ] allow specifying state file (to allow source to be mounted ro)
* [ ] allow modification / re-calculation of target size.
      warn/make sure some space is available for the state file 
* [x] show copy progress
* [ ] search/list targets
* [ ] restore, partial restore
