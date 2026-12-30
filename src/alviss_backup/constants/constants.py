target_state_file = ".alviss-state-target.json"
# appended to the name of a state file while it is being written, a leftover is replaced by the next save
state_staging_suffix = ".alviss-tmp"
archive_directory = ".alviss-archive"
# temporary name of files in the target root while they are being moved
move_staging_prefix = ".alviss-move-"
# temporary name of files next to their destination while they are being copied
copy_staging_prefix = ".alviss-copy-"
target_id_file = ".alviss-target-id"
# files in the target root which are neither backed up nor considered as backup
target_own_files = (target_state_file, target_state_file + state_staging_suffix, target_id_file)
