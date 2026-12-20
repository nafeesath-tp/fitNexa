import { useState, useEffect } from 'react';
import toast from 'react-hot-toast';

import { trainerApi } from '../../services/trainer/trainerApi';
import { useTrainerStore } from '../../stores/trainerStore';
import TrainerProfileForm from '../../components/forms/TrainerProfileForm';
import PageLoader from '../../components/ui/PageLoader';
import { Container, PageHeader } from '../../components/ui/LayoutComponents';

const EDITABLE_FIELDS = [
  'first_name',
  'last_name',
  'phone',
  'bio',
  'experience',
  'specialization',
  'profile_image',
  'certificate',
];

const normalizeProfileForForm = (profileData) => {
  const normalized = { ...profileData };
  if (normalized.specialization && typeof normalized.specialization === 'object') {
    normalized.specialization = normalized.specialization.id;
  }
  return normalized;
};

const extractErrorMessage = (error) => {
  const data = error?.response?.data;
  if (data?.errors && typeof data.errors === 'object') {
    const firstVal = Object.values(data.errors)[0];
    if (Array.isArray(firstVal) && firstVal[0]) return firstVal[0];
    if (typeof firstVal === 'string') return firstVal;
  }
  return data?.message || data?.detail || 'An error occurred during profile update.';
};

const EditProfile = () => {
  const { profile, setProfile } = useTrainerStore();
  const [isLoading, setIsLoading] = useState(false);
  const [isFetching, setIsFetching] = useState(() => !profile);
  const [initialData, setInitialData] = useState(() =>
    profile ? normalizeProfileForForm(profile) : null
  );

  useEffect(() => {
    if (profile) {
      return undefined;
    }

    let ignore = false;
    trainerApi.getProfile()
      .then((response) => {
        if (ignore) return;
        if (response.success) {
          setProfile(response.data);
          setInitialData(normalizeProfileForForm(response.data));
        }
      })
      .catch(() => {
        if (!ignore) toast.error('Failed to load profile data.');
      })
      .finally(() => {
        if (!ignore) setIsFetching(false);
      });

    return () => {
      ignore = true;
    };
  }, [profile, setProfile]);

  const onSubmit = async (data) => {
    try {
      setIsLoading(true);

      const formData = new FormData();
      EDITABLE_FIELDS.forEach((key) => {
        if (key === 'profile_image' || key === 'certificate') {
          if (data[key] instanceof FileList && data[key].length > 0) {
            formData.append(key, data[key][0]);
          }
        } else if (data[key] !== undefined && data[key] !== null) {
          formData.append(key, data[key]);
        }
      });

      const response = await trainerApi.updateProfile(formData);
      if (response.success) {
        toast.success(response.message || 'Profile updated successfully!');
        setProfile(response.data);
        setInitialData(normalizeProfileForForm(response.data));
      } else {
        toast.error(response.message || 'Failed to update profile.');
      }
    } catch (error) {
      toast.error(extractErrorMessage(error));
    } finally {
      setIsLoading(false);
    }
  };

  if (isFetching) {
    return <PageLoader />;
  }

  return (
    <Container className="py-8">
      <PageHeader 
        title="Edit Profile"
        description="Update your professional details and certifications"
      />
      <div className="mt-8 flex justify-center">
        <TrainerProfileForm 
          initialValues={initialData}
          onSubmit={onSubmit} 
          isLoading={isLoading} 
          isEditMode={true} 
        />
      </div>
    </Container>
  );
};

export default EditProfile;
