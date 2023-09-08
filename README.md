# alvíss-backup

````
# for development
pip install --editable .
# then run
python3 -m alviss_backup
# or
python3 src/alviss_backup/main.py
````

# Planned features
* [x] show copy progress
* [x] allow specifying state file (to allow source to be mounted ro)
* [x] mark files in offline targets as to_be_archived with timestamp?
* [x] archive directory permissions
* [x] archive check when overriding previously archived files, replace nodes / do not create duplicate node entries!
* [ ] ~~do not store source tree in state?~~ required for restore
* [x] truncate file copy progress
* [x] prevent duplicate runs.
* [x] add -v (--verbose) and -q (--quiet) options to configure log levels (DEBUG,WARN) set INFO by default
* [x] allow modification / re-calculation of target size.
* [x] make sure some space is available for the state file
* [x] prevent out of space with many small files due to disk block size
* [ ] performance metrics / optimization
* [ ] file hashing / otherwise detect moves?
* [ ] cleanup backup module / split functions into different files
* [ ] search/list targets
* [ ] restore, partial restore
* [ ] tests
* [ ] package and deploy to pip / docker registry
* [ ] publish
